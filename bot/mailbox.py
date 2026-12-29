"""Read YOUR mailbox (Settings: "read_mail", IMAP) for two things only: answers of companies to applications the bot
sent (a rejection, an invitation), and the security code a site e-mails before it takes an application.
The mailbox is opened read-only: nothing is marked, moved, deleted or sent."""
import email
import email.utils
import imaplib
import re
import time
from email.header import decode_header, make_header

from . import db

EVERY_SEC = 15 * 60
REJECTED = (r"unfortunately|regret to inform|not (be )?(moving|proceed\w*|progress\w*) (forward|further)|decided (not )?to (move|proceed) (forward )?with other|"
            r"other candidates|not been (successful|selected)|will not be (moving|proceeding)|position has been filled|"
            r"leider|absage|bedauern|nicht (weiter )?berücksichtig|anderen? (bewerber|kandidat)\w*|für (eine|einen) andere\w* \w+ entschieden|helaas")
INTERVIEW = (r"invite you (to|for) (an?|the) (\w+ )?(interview|call|conversation|meeting)|like to (schedule|arrange|set up|invite)|schedule (an?|your) (\w+ )?(interview|call)|"
             r"your availability|book (a|your) (slot|time|call)|calendly\.com|laden (sie|dich) .{0,40}(gespräch|interview|kennenlernen)|"
             r"einladung zum (\w+ )?(gespräch|interview)|termin(e)? (für|zum) (ein )?(gespräch|interview|kennenlernen)|zu einem (\w+ )?(gespräch|interview) einladen")
GENERIC = {"gmail", "googlemail", "outlook", "hotmail", "yahoo", "personio", "greenhouse", "recruitee", "softgarden", "teamtailor", "workday",
           "myworkdayjobs", "linkedin", "lever", "smartrecruiters", "ashbyhq", "workable", "successfactors", "mail", "email", "jobs", "careers",
           "noreply", "no-reply", "notifications", "talent", "hire", "icims", "join", "bamboohr", "jobvite", "www", "com", "de", "io", "co", "net", "org", "eu"}
CODE_WORDS = r"security code|verification code|confirmation code|sicherheitscode|bestätigungscode|verifizierungscode|one[- ]time|\bcode\b"


def configured(run):
    return bool(run.get("read_mail") and str(run.get("imap_host") or "").strip() and str(run.get("imap_user") or "").strip()
                and str(run.get("imap_password") or ""))


def _text(msg):
    plain, html = "", ""
    for part in (msg.walk() if msg.is_multipart() else [msg]):
        if part.get_content_maintype() != "text" or "attachment" in str(part.get("Content-Disposition") or "").lower():
            continue
        try:
            body = part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", "replace")
        except Exception:
            continue
        if part.get_content_subtype() == "plain":
            plain += body
        else:
            html += body
    if not plain and html:
        plain = re.sub(r"(?is)<(script|style).*?</\1>", " ", html)
        plain = re.sub(r"<[^>]+>", " ", plain)
    return re.sub(r"\s+", " ", plain).strip()[:6000]


def _head(v):
    try:
        return str(make_header(decode_header(v or "")))
    except Exception:
        return str(v or "")


def fetch(run, since, limit=40):
    """The newest mails since that moment, as dicts (id, sender, subject, ts, text). [] when it cannot be read."""
    box = imaplib.IMAP4_SSL(str(run["imap_host"]).strip(), int(run.get("imap_port") or 993), timeout=25)
    try:
        box.login(str(run["imap_user"]).strip(), str(run["imap_password"]))
        box.select("INBOX", readonly=True)
        day = time.strftime("%d-%b-%Y", time.gmtime(since - 86400))
        ok, data = box.search(None, "SINCE", day)
        out = []
        for num in (data[0].split() if ok == "OK" and data and data[0] else [])[-limit:]:
            ok, got = box.fetch(num, "(BODY.PEEK[])")
            if ok != "OK" or not got or not isinstance(got[0], tuple):
                continue
            msg = email.message_from_bytes(got[0][1])
            try:
                ts = email.utils.parsedate_to_datetime(msg.get("Date")).timestamp()
            except Exception:
                ts = time.time()
            if ts >= since:
                out.append({"id": str(msg.get("Message-ID") or num), "sender": _head(msg.get("From")), "subject": _head(msg.get("Subject")), "ts": ts, "text": _text(msg)})
        return out
    finally:
        try:
            box.logout()
        except Exception:
            pass


def classify(mail):
    """'rejected', 'interview' or None. Only clear wording counts; "we received your application" is neither."""
    text = (mail.get("subject", "") + " " + mail.get("text", "")).lower()
    if re.search(REJECTED, text):
        return "rejected"
    if re.search(INTERVIEW, text):
        return "interview"
    return None


def _labels(host):
    return {l for l in re.split(r"[.\-]", (host or "").lower()) if len(l) >= 3 and l not in GENERIC}


def _company_key(name):
    name = re.sub(r"\b(gmbh|ag|se|kg|co|inc|ltd|llc|b\.?v\.?|s\.?a\.?|plc|group|gruppe|holding|& co\.?)\b", " ", (name or "").lower())
    return re.sub(r"[^a-z0-9äöüß]+", " ", name).strip()


def job_of(mail, jobs):
    """The application this mail is about: the company's name stands in the sender or subject, or the mail comes from the
    company's own address. None when no job, or jobs of several companies, fit."""
    m = re.search(r"@([\w.\-]+)", mail.get("sender", ""))
    dom = _labels(".".join(m.group(1).split(".")[-2:-1])) if m else set()   # the name before the ending: mail.acme.com -> acme
    head = " " + re.sub(r"[^a-z0-9äöüß]+", " ", (mail.get("sender", "") + " " + mail.get("subject", "")).lower()) + " "
    hits = []
    for j in jobs:
        if mail["ts"] < (j.get("applied_at") or 0):
            continue
        comp = _company_key(j.get("company"))
        site = _labels(j.get("site") or db.host(j.get("url") or ""))
        if (len(comp) >= 4 and f" {comp} " in head) or (dom & site) or (len(comp) >= 4 and comp.replace(" ", "") in dom):
            hits.append(j)
    if not hits or len({_company_key(j.get("company")) or j.get("site") for j in hits}) > 1:
        return None
    title = lambda j: re.sub(r"\(.*?\)", "", (j.get("title") or "").lower()).strip()
    named = [j for j in hits if len(title(j)) >= 8 and title(j) in (mail.get("subject", "") + " " + mail.get("text", "")).lower()]
    pick = named or hits
    return pick[0] if len(pick) == 1 or named else (max(pick, key=lambda j: j.get("applied_at") or 0) if len(pick) > 1 and not named else pick[0])


def code_in(mails, site):
    """The security code in the newest fitting mail: it names a code and comes from (or names) that site."""
    plain = {"www", "com", "de", "io", "co", "net", "org", "eu", "job", "jobs", "boards", "careers", "career", "apply", "app"}
    want = {l for h in re.findall(r"[\w\-]+(?:\.[\w\-]+)+", site.lower()) for l in re.split(r"[.\-]", h) if len(l) >= 3 and l not in plain}
    for mail in sorted(mails, key=lambda m: -m["ts"]):
        text = mail["subject"] + " " + mail["text"]
        if not re.search(CODE_WORDS, text, re.I):
            continue
        if want and not any(l in (mail["sender"] + " " + text).lower() for l in want):
            continue
        m = re.search(r"(?:code|kode)\W{0,40}?\b([A-Z0-9]{6,8})\b", text, re.I) or re.search(r"\b(\d{6,8})\b", text)
        if m and re.search(r"\d", m.group(1)):
            return m.group(1)
    return ""


def find_code(run, site, since):
    if not configured(run):
        return ""
    try:
        return code_in(fetch(run, since, 15), site)
    except Exception:
        return ""


def apply_outcomes(mails):
    """Write what the mails say onto the applications. Returns [(job id, outcome)]."""
    jobs = db.q("SELECT id, title, company, site, url, applied_at FROM jobs WHERE status='applied' AND IFNULL(outcome,'')='' AND applied_at IS NOT NULL")
    seen = db.get_setting("mail_seen", []) or []
    done = []
    for mail in mails:
        if mail["id"] in seen:
            continue
        seen.append(mail["id"])
        kind = classify(mail)
        job = job_of(mail, jobs) if kind else None
        if not job:
            continue
        db.x("UPDATE jobs SET outcome=? WHERE id=? AND IFNULL(outcome,'')=''", (kind, job["id"]))
        db.log(f"MAIL: \"{mail['subject'][:80]}\" from {mail['sender'][:60]} reads like {'a rejection' if kind == 'rejected' else 'an invitation'} "
               f"for job #{job['id']} {job.get('title') or ''} - marked as '{kind}' (change it on the Jobs tab if that is wrong)")
        jobs = [j for j in jobs if j["id"] != job["id"]]
        done.append((job["id"], kind))
    db.set_setting("mail_seen", seen[-400:])
    return done


def tick(run, now=None):
    """Called by the bot between jobs: looks into the mailbox every 15 minutes."""
    now = time.time() if now is None else now
    if not configured(run) or now - float(db.get_setting("mail_checked", 0) or 0) < EVERY_SEC:
        return
    db.set_setting("mail_checked", now)
    try:
        apply_outcomes(fetch(run, now - 3 * 86400))
    except Exception as e:
        if not db.get_setting("mail_error"):
            db.log(f"could not read the mailbox ({str(e)[:120]}) - check the IMAP settings", "warn")
        db.set_setting("mail_error", str(e)[:200])
    else:
        db.set_setting("mail_error", "")
