"""Sites that only take applications from people with an account (setting "make_accounts", OFF unless you switch it on).

With the setting on, the bot makes ONE account per site, for you, with your own name and e-mail from the profile and a
password it makes up for that site alone, and logs in with it the next time. The accounts are listed on the Dashboard
(site, e-mail, password), so they are yours to use and to delete. What the bot does not do, with or without the setting:
solve a captcha (it waits for you), make up anything about you, make a second account where one exists, or make an
account in a dry run. A site that wants the e-mail confirmed gets that from you - or from your mailbox when "read_mail"
is on. Passwords are kept encrypted in your data folder; the key lies next to them (accounts.key)."""
import os
import re
import secrets
import string
import time

from . import db, forms
from .forms import NeedsYou

SCHEMA = "CREATE TABLE IF NOT EXISTS site_accounts (host TEXT PRIMARY KEY, email TEXT, secret TEXT, state TEXT, created REAL, used REAL)"

# What the page is: a log-in, a sign-up, a first step that only asks for the e-mail, or neither. Tags what it found.
PAGE_JS = r"""
() => {
  const vis = e => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e);
    return s.visibility !== 'hidden' && s.display !== 'none' && r.width > 0 && r.height > 0 && !e.disabled; };
  const clean = t => (t || '').replace(/\s+/g, ' ').trim();
  const text = e => clean(e.innerText || e.value || e.getAttribute('aria-label') || '').replace(/[\s!.›»→>]+$/, '');
  const label = e => { let t = '';
    if (e.id) { const l = document.querySelector('label[for="' + CSS.escape(e.id) + '"]'); t = clean(l && l.innerText); }
    if (!t) t = clean((e.getAttribute('aria-labelledby') || '').split(/\s+/).map(i => { const x = document.getElementById(i); return x ? x.innerText : ''; }).join(' '));
    if (!t) t = clean(e.getAttribute('aria-label')) || clean(e.closest('label') && e.closest('label').innerText) || clean(e.placeholder);
    return t + ' ' + [e.name, e.id, e.autocomplete].join(' '); };
  let n = Date.now() % 100000 * 1000;
  const tag = e => { if (!e.dataset.jba) e.dataset.jba = String(++n); return e.dataset.jba; };
  const SIGNUP = /sign ?up|register|registrier|create (an |my |your )?(account|profile)|(konto|account|profil) (erstellen|anlegen)|neu hier|new user|neues konto|join now|get started|jetzt registrieren|noch kein (konto|account)/i;
  const LOGIN = /^(log ?in|sign ?in|anmelden|einloggen|login|log in to|zum login|already have an account.*|bereits registriert.*|ich habe (bereits )?ein konto.*)$/i;
  const NEXT = /^(next|continue|weiter|fortfahren|continue with e-?mail|mit e-?mail fortfahren)$/i;
  const SOCIAL = /google|linkedin|facebook|apple|microsoft|xing|github|sso|seek|indeed/i;
  const pws = [...document.querySelectorAll('input[type=password]')].filter(vis);
  const scope = (pws[0] && (pws[0].closest('form') || pws[0].closest('[role=dialog], main, body'))) || document;
  const inputs = [...scope.querySelectorAll('input, select')].filter(vis);
  const find = rx => { const e = inputs.find(i => !/password|checkbox|radio|hidden|submit|button|file/.test(i.type) && rx.test(label(i))); return e ? tag(e) : null; };
  const out = { kind: null, pw: pws.map(tag), email: null, first: null, last: null, name: null, phone: null, checks: [], button: null, toSignup: null, toLogin: null, text: '' };
  const mail = inputs.find(i => i.type === 'email' || (!/password|checkbox|radio|hidden|submit|button|file/.test(i.type) && /e-?mail|user ?name|benutzername|login/i.test(label(i))));
  out.email = mail ? tag(mail) : null;
  out.first = find(/first ?name|vorname|given/i); out.last = find(/last ?name|nachname|surname|family/i);
  out.name = out.first || out.last ? null : find(/^(full ?name|name|ihr name|dein name)\b|fullname/i);
  out.phone = find(/phone|telefon|mobil|handy/i);
  const buttons = [...document.querySelectorAll('button, input[type=submit], a, [role=button]')].filter(vis).map(e => [e, text(e)]).filter(([e, t]) => t && t.length <= 50 && !SOCIAL.test(t));
  const inScope = buttons.filter(([e]) => scope === document || scope.contains(e));
  const sub = inScope.filter(([e]) => e.tagName !== 'A' && ((e.type || '').toLowerCase() === 'submit' || e.tagName === 'BUTTON'));
  const pick = rx => { const b = sub.find(([e, t]) => rx.test(t)); return b ? b[0] : null; };
  const words = clean((scope === document ? document.body : scope).innerText).slice(0, 1500);
  const up = buttons.find(([e, t]) => SIGNUP.test(t)), inn = buttons.find(([e, t]) => LOGIN.test(t));
  if (pws.length) {
    const b = pick(SIGNUP), l = pick(LOGIN);
    const signup = pws.length >= 2 || (b && !l) || (!l && !!(out.first || out.last || out.name));
    out.kind = signup ? 'signup' : 'login';
    const btn = signup ? (b || (sub.length === 1 ? sub[0][0] : null) || pick(/submit|senden|weiter|continue|next/i)) : (l || (sub.length === 1 ? sub[0][0] : null) || pick(/submit|weiter|continue|next/i));
    out.button = btn ? tag(btn) : null;
    if (!signup && up && up[0] !== btn) out.toSignup = tag(up[0]);
    if (signup && inn && inn[0] !== btn) out.toLogin = tag(inn[0]);
    // boxes that must be ticked to get an account: the terms and the privacy note - never the newsletter
    [...scope.querySelectorAll('input[type=checkbox]')].forEach(c => { const t = label(c);
      const must = c.required || c.getAttribute('aria-required') === 'true' || /terms|conditions|privacy|datenschutz|agb|nutzungsbedingung|einwillig|consent|i agree|ich (stimme|akzeptiere|habe)/i.test(t);
      if (must && !/newsletter|marketing|werbung|angebote|job ?alert|talent (pool|community)|updates/i.test(t) && !c.checked) out.checks.push(tag(c)); });
  } else if (mail && pick(NEXT) && /log ?in|sign ?in|anmeld|e-?mail/i.test(words)) {
    out.kind = 'email'; out.button = tag(pick(NEXT));
  } else {
    if (up) out.toSignup = tag(up[0]);
    if (inn) out.toLogin = tag(inn[0]);
  }
  out.text = words;
  return out;
}
"""
WRONG_RX = r"(incorrect|invalid|wrong|falsch\w*|ungültig\w*) [^.]{0,40}(password|passwort|credentials|login|anmeldedaten|e-?mail)|" \
           r"(password|passwort|anmeldedaten|zugangsdaten)[^.]{0,40}(incorrect|invalid|wrong|falsch|ungültig|stimm\w+ nicht)|" \
           r"login failed|anmeldung fehlgeschlagen|could ?n[o']t (log|sign) you in"
EXISTS_RX = r"already (registered|exists|in use|have an account|taken)|bereits (registriert|vergeben|vorhanden)|existiert bereits|account (already )?exists"
VERIFY_RX = r"(verify|confirm|bestätig\w*|aktivier\w*|activate)[^.]{0,60}(e-?mail|address|adresse|konto|account)|" \
            r"(e-?mail|link)[^.]{0,60}(sent|gesendet|geschickt|verschickt)|check your (inbox|e-?mail)|prüfe (dein|ihr) postfach|wir haben (dir|ihnen) eine e-?mail"
LINK_RX = r"https?://[^\s\"'<>)\]]+"


def _ok():
    db.x(SCHEMA)


def _box():
    from cryptography.fernet import Fernet
    path = os.path.join(db.user_dir(), "accounts.key")
    if not os.path.exists(path):
        with open(path, "wb") as f:
            f.write(Fernet.generate_key())
    return Fernet(open(path, "rb").read().strip())


def site(url):
    """The site an account belongs to: the last two parts of the address, so every page of it uses the same account
    (the whole address where the site is one of many on a shared system: acme.wd3.myworkdayjobs.com)."""
    # the whole address, always: "the last two parts" would make one account of acme.teamtailor.com and other.teamtailor.com
    # (or of everything under co.uk) - and a password made for one company must never be typed at another
    return re.sub(r"^www\.", "", db.host(url).lower())


def get(url):
    _ok()
    r = db.q("SELECT * FROM site_accounts WHERE host=?", (site(url),))
    if not r:
        return None
    try:
        pw = _box().decrypt(r[0]["secret"].encode()).decode()
    except Exception:
        pw = ""
    return {"host": r[0]["host"], "email": r[0]["email"], "password": pw, "state": r[0]["state"], "created": r[0]["created"], "used": r[0]["used"]}


def save(url, email, password, state):
    _ok()
    db.x("INSERT INTO site_accounts(host,email,secret,state,created,used) VALUES(?,?,?,?,?,?) "
         "ON CONFLICT(host) DO UPDATE SET email=excluded.email, secret=excluded.secret, state=excluded.state, used=excluded.used",
         (site(url), email, _box().encrypt(password.encode()).decode(), state, time.time(), time.time()))


def mark(url, state):
    _ok()
    db.x("UPDATE site_accounts SET state=?, used=? WHERE host=?", (state, time.time(), site(url)))


def forget(host):
    _ok()
    db.x("DELETE FROM site_accounts WHERE host=?", (host,))


def listing():
    _ok()
    return [get("https://" + r["host"] + "/") for r in db.q("SELECT host FROM site_accounts ORDER BY created DESC")]


def new_password():
    """A password for one site only: long, with every kind of character a site may ask for."""
    letters = "".join(secrets.choice(string.ascii_letters) for _ in range(12))
    return "Jb" + letters + str(secrets.randbelow(900) + 100) + secrets.choice("!#%+") + "x"


def _type(page, tag, value):
    if not tag or not value:
        return
    e = page.locator(f'[data-jba="{tag}"]').first
    try:
        if e.evaluate("e => e.tagName") == "SELECT":
            return
        e.click(timeout=3000)
        e.fill("")
        e.type(str(value), delay=25)
    except Exception:
        try:
            e.fill(str(value))
        except Exception:
            pass


def _click(page, tag):
    e = page.locator(f'[data-jba="{tag}"]').first
    try:
        e.scroll_into_view_if_needed(timeout=3000)
        e.click(timeout=5000)
    except Exception:
        e.evaluate("e => e.click()")


def verify_link(run, url, since, fetch=None):
    """The link a site e-mails to confirm the address, out of your mailbox - only with "read_mail" on. '' if none."""
    from . import mailbox
    if not mailbox.configured(run):
        return ""
    label = site(url).split(".")[0]
    try:
        mails = (fetch or mailbox.fetch)(run, since, 15)
    except Exception:
        return ""
    for m in mails:
        whole = " ".join(str(m.get(k) or "") for k in ("from", "subject", "text", "body", "html"))
        if label not in whole.lower() or not re.search(r"verif|confirm|bestätig|aktivier|activate", whole, re.I):
            continue
        links = [u.rstrip(".,;") for u in re.findall(LINK_RX, whole)]
        good = [u for u in links if re.search(r"verif|confirm|activat|bestaetig|aktivier|token|validate", u, re.I) and not re.search(r"unsubscribe|abmelden|privacy|datenschutz", u, re.I)]
        if good:
            return good[0]
    return ""


def _said(page):
    """The text of the page - also right after a click that loads another page."""
    for _ in range(3):
        try:
            return page.evaluate("() => document.body.innerText.slice(0, 5000)")
        except Exception:
            page.wait_for_timeout(1500)
    return ""


def enter(page, profile, run, status=lambda t: None):
    """The page wants a login or an account. Log in with the account the bot made for this site, or make one.
    Returns when the bot is in (no login on the page any more). Raises NeedsYou with what you have to do otherwise."""
    if not run.get("make_accounts"):
        raise NeedsYou("this site needs an account / login - apply yourself")
    email = (profile.get("email") or "").strip()
    if not email:
        raise NeedsYou("this site needs an account - the profile has no e-mail address to make one with")
    began, made, inside, mailed = time.time(), False, False, 0
    for step in range(7):
        if not forms.wait_captcha(page, run.get("captcha_wait_minutes", 3), status):
            raise NeedsYou("a captcha came up at the login / sign-up and was not solved in time - solve it in the open tab")
        try:
            info = page.evaluate(PAGE_JS)
        except Exception:
            page.wait_for_timeout(1500)
            continue
        acct, where = get(page.url), site(page.url)
        if not info["kind"]:
            if inside or (step and not info["toLogin"] and not info["toSignup"]):
                return page   # logged in, and no password box on the page any more: the bot is in
            go = info["toLogin"] if acct and acct["state"] != "trying" and info["toLogin"] else info["toSignup"] or info["toLogin"]
            if not go:
                if step:
                    return page
                raise NeedsYou("this site needs an account / login and shows no way to make one - apply yourself")
            _click(page, go)
            page.wait_for_timeout(3000)
            continue
        if info["kind"] == "email":
            mailed += 1
            if mailed > 2:   # the same step again: pressing on would only lock you out ("try again in a few minutes")
                raise NeedsYou(f"{where} needs an account / login and does not go on after your e-mail address ({re.sub(chr(10), ' ', _said(page))[:100].strip()}) - log in or sign up yourself in the open tab")
            _type(page, info["email"], acct["email"] if acct else email)
            _click(page, info["button"])
            page.wait_for_timeout(3000)
            continue
        if info["kind"] == "login":
            if inside:   # the login is there again after the bot logged in: the site did not take it
                raise NeedsYou(f"{where} shows the login again after the bot logged in - log in yourself in the open tab; the account is on the Dashboard")
            if not acct or acct["state"] == "trying":
                if info["toSignup"]:
                    _click(page, info["toSignup"])
                    page.wait_for_timeout(3000)
                    continue
                raise NeedsYou(f"{where} asks for a login and the bot has no account there (and sees no way to make one) - apply yourself")
            if not info["button"]:
                raise NeedsYou(f"{where}: no Log in button found - log in yourself in the open tab (the account is on the Dashboard)")
            status(f"logging in at {where} with the account made for it")
            _type(page, info["email"], acct["email"])
            _type(page, info["pw"][0], acct["password"])
            _click(page, info["button"])
            page.wait_for_timeout(4500)
            said = _said(page)
            if re.search(WRONG_RX, said, re.I):
                raise NeedsYou(f"{where} did not take the login the bot has for it (changed by you, or the e-mail is not confirmed yet?) - "
                               "log in yourself in the open tab; the account is on the Dashboard")
            mark("https://" + where + "/", "ok")
            inside = True
            continue
        # ---- sign-up ----
        if run.get("dry_run"):
            raise NeedsYou(f"{where} needs an account. Dry run: the bot makes no account - switch the dry run off, or make it yourself")
        if acct and acct["state"] != "trying" and not made:
            if info["toLogin"]:
                _click(page, info["toLogin"])
                page.wait_for_timeout(3000)
                continue
            raise NeedsYou(f"the bot has an account at {where} already and found no Log in there - log in yourself (the account is on the Dashboard)")
        if made:   # the sign-up form is still there after sending it: the site did not take it
            err = re.sub(r"\s+", " ", info["text"])[:160]
            raise NeedsYou(f"{where} did not take the sign-up - finish it in the open tab (e-mail and password are on the Dashboard): {err}")
        if not info["button"] or not info["email"]:
            raise NeedsYou(f"{where}: the sign-up form could not be read - make the account yourself")
        password = acct["password"] if acct else new_password()
        save(page.url, email, password, "trying")   # kept before it is sent: a password that is in use must never be lost
        status(f"making your account at {where}")
        first, last = (profile.get("first_name") or "").strip(), (profile.get("last_name") or "").strip()
        _type(page, info["email"], email)
        _type(page, info["first"], first)
        _type(page, info["last"], last)
        _type(page, info["name"], (first + " " + last).strip())
        _type(page, info["phone"], profile.get("phone"))
        for tag in info["pw"]:
            _type(page, tag, password)
        for tag in info["checks"]:
            try:
                page.locator(f'[data-jba="{tag}"]').first.check(timeout=3000)
            except Exception:
                page.locator(f'[data-jba="{tag}"]').first.evaluate("e => e.click()")
        if not forms.wait_captcha(page, run.get("captcha_wait_minutes", 3), status):
            raise NeedsYou(f"a captcha came up at the sign-up of {where} and was not solved in time - finish it in the open tab (e-mail and password are on the Dashboard)")
        _click(page, info["button"])
        made = True
        page.wait_for_timeout(5000)
        said = _said(page)
        if re.search(EXISTS_RX, said, re.I):
            if acct:
                # the bot tried here before and the site did make the account then: the password it kept is the right one
                mark("https://" + where + "/", "made")
                made = False
                continue
            forget(where)
            raise NeedsYou(f"{where} says there is an account with your e-mail already (one you made yourself) - log in there yourself")
        db.log(f"ACCOUNT: made your account at {where} ({email}) - it is listed on the Dashboard")
        db.improved(f"made your account at {where}: jobs there are applied to with it from now on")
        mark("https://" + where + "/", "made")   # where the sign-up was, not where the site went afterwards
        inside = True
        if forms.code_step(page):
            code = forms.wait_code(page, where, run.get("code_wait_minutes", 10), status)
            if code is None:
                raise NeedsYou(f"account made at {where}; the site e-mailed you a code and nobody typed it in time - type it in the open tab")
            if code:
                forms.type_code(page, code)
                page.wait_for_timeout(4000)
            continue
        if re.search(VERIFY_RX, said, re.I):
            link = ""
            for _ in range(6):   # the mail takes a moment
                link = verify_link(run, page.url, began - 60)
                if link or not run.get("read_mail"):
                    break
                page.wait_for_timeout(10000)
            if not link:
                raise NeedsYou(f"account made at {where}: the site sent you an e-mail to confirm the address - press the link in it, then press Try again")
            page.goto(link, wait_until="domcontentloaded", timeout=45000)
            page.wait_for_timeout(3000)
            mark(page.url if site(page.url) == where else "https://" + where + "/", "ok")
            continue
    raise NeedsYou(f"the login / sign-up at {site(page.url)} did not come to an end - finish it in the open tab (the account is on the Dashboard)")
