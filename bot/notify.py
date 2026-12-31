"""E-mail to yourself when the bot needs you, and one summary a day. Off until you switch it on in the Settings and
enter the mail server of your own e-mail account. The mails go from your account to your own address, nowhere else.
Nothing here ever raises: a mail that cannot be sent is a line in the log, the bot goes on."""
import smtplib
import ssl
import time
from email.message import EmailMessage

from . import db

GAP_SEC = 20 * 60      # at most one "needs you" mail in this time: what happens meanwhile is collected
MAX_LINES = 40


def configured(run):
    return bool(run.get("notify_email") and str(run.get("smtp_host") or "").strip()
                and str(run.get("notify_to") or run.get("smtp_user") or "").strip())


def send(run, subject, body):
    """Send one mail with the settings given. Returns (True, "") or (False, why)."""
    host = str(run.get("smtp_host") or "").strip()
    user = str(run.get("smtp_user") or "").strip()
    to = str(run.get("notify_to") or "").strip() or user
    if not host or not to:
        return False, "the mail server or the address is missing"
    try:
        port = int(run.get("smtp_port") or 587)
    except (TypeError, ValueError):
        port = 587
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject[:150], user or to, to
    msg.set_content(body)
    try:
        if port == 465:
            server = smtplib.SMTP_SSL(host, port, timeout=20, context=ssl.create_default_context())
        else:
            server = smtplib.SMTP(host, port, timeout=20)
        try:
            if port != 465:
                server.ehlo()
                if server.has_extn("starttls"):
                    server.starttls(context=ssl.create_default_context())
                    server.ehlo()
            if user:
                server.login(user, str(run.get("smtp_password") or ""))
            server.send_message(msg)
        finally:
            try:
                server.quit()
            except Exception:
                pass
        return True, ""
    except Exception as e:
        return False, str(e)[:200]


def event(run, text):
    """Something you should know about: kept until the next mail goes out."""
    if not configured(run):
        return
    try:
        lines = db.get_setting("notify_pending", []) or []
        lines.append(time.strftime("%H:%M") + "  " + str(text)[:300])
        db.set_setting("notify_pending", lines[-MAX_LINES:])
    except Exception:
        pass


def _counts():
    n = {r["status"]: r["n"] for r in db.q("SELECT status, COUNT(*) n FROM jobs WHERE " + db.SHOWN + " GROUP BY status")}
    open_q = db.q("SELECT COUNT(*) n FROM questions WHERE answer IS NULL OR answer=''")[0]["n"]
    return (f"Applied today: {db.applied_today('%')}\nApplied in total: {n.get('applied', 0)}\n"
            f"Questions waiting for your answer: {open_q}\nJobs that need you: {n.get('needs_you', 0)}\n"
            f"Queued: {n.get('new', 0)}\n\nDashboard: http://127.0.0.1:5005")


def tick(run, now=None):
    """Called by the bot between jobs: sends what has collected, and the summary of the day."""
    try:
        if not configured(run):
            if db.get_setting("notify_pending"):
                db.set_setting("notify_pending", [])
            return
        now = now or time.time()
        st = db.get_setting("notify_state", {}) or {}
        lines = db.get_setting("notify_pending", []) or []
        if lines and now - float(st.get("last") or 0) >= GAP_SEC:
            ok, why = send(run, f"JobBot needs you ({len(lines)})", "\n".join(lines) + "\n\n" + _counts())
            st["last"] = now   # also after a failure: not a new try every few seconds
            db.set_setting("notify_state", st)
            if ok:
                db.set_setting("notify_pending", [])
            else:
                db.log(f"e-mail could not be sent: {why}", "warn")
        t = time.localtime(now)
        day = time.strftime("%Y-%m-%d", t)
        try:
            hour = int(run.get("notify_summary_hour"))
        except (TypeError, ValueError):
            hour = -1
        if 0 <= hour <= 23 and t.tm_hour >= hour and st.get("day") != day:
            st["day"] = day
            db.set_setting("notify_state", st)
            ok, why = send(run, f"JobBot today: {db.applied_today('%')} application(s)", _counts())
            if not ok:
                db.log(f"e-mail could not be sent: {why}", "warn")
    except Exception as e:
        try:
            db.log(f"e-mail: {str(e)[:150]}", "warn")
        except Exception:
            pass
