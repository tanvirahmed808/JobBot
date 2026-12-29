"""Apply on company / ATS career pages (Personio, Recruitee, Softgarden, Teamtailor, generic)."""
import re

from . import brain, db, forms, notify
from . import tailor
from .forms import NeedAnswers, NeedsYou  # noqa: F401  (re-exported)

# sites that force an account, password or e-mail login link: the bot will not create accounts
ACCOUNT_SITES = r"myworkdayjobs|workday\.com|successfactors|avature\.net|taleo|icims\.com|oraclecloud|" \
                r"join\.com|smartrecruiters\.com/.*/login|brassring|jobvite\.com/.*/login"

BUTTONS_JS = r"""
() => {
  const vis = e => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e);
    return s.visibility !== 'hidden' && s.display !== 'none' && r.width > 0 && r.height > 0; };
  const SUBMIT = /^(submit( my)?( application)?|send( application)?|bewerbung (ab)?senden|bewerbung abschicken|absenden|abschicken|senden|jetzt bewerben|apply( now)?|bewerben)$/i;
  const NEXT = /^(next|weiter|continue|fortfahren|nächster schritt|zum nächsten schritt|zum letzten schritt|to the next step|save and continue|speichern und weiter)$/i;
  const OPEN = /^(apply( now| today| online| here| directly)?|apply (for|to) (this |the )?(job|role|position|vacancy)|(jetzt |hier |direkt |jetzt direkt |jetzt online |online )?bewerben|zur (online[- ]?)?bewerbung|(zum )?bewerbungsformular( ausfüllen| öffnen)?|bewerbung starten|online[- ]bewerbung|bewirb dich( jetzt| hier)?|jetzt bewerben und durchstarten|start (your |my )?application|i'?m interested|application form)$/i;
  let n = Date.now() % 100000 * 1000 + 500;
  const out = { submit: null, next: null, open: null, openHref: null, mail: null };
  const here = location.href.split('#')[0];
  document.querySelectorAll('button, input[type=submit], a, [role=button]').forEach(e => {
    if (!vis(e)) return;
    const t = ((e.innerText || e.value || e.getAttribute('aria-label') || '') + '').replace(/\s+/g, ' ').replace(/[\s!.›»→>]+$/, '').replace(/^[\s›»→>]+/, '').trim();
    if (!t || t.length > 40) return;
    const href = e.tagName === 'A' ? (e.getAttribute('href') || '') : '';
    if (/^mailto:/i.test(href)) {
      // a company that takes applications by e-mail: that is not a form the bot could fill
      if (!out.mail && (OPEN.test(t) || /bewerb|appl|karriere|career|jobs?@|hr@|recruit/i.test(t + ' ' + href))) out.mail = href.slice(7).split('?')[0];
      return;
    }
    const inForm = !!e.closest('form');
    const tag = () => { if (!e.dataset.jbb) e.dataset.jbb = String(++n); return e.dataset.jbb; };
    if (NEXT.test(t) && !out.next) out.next = tag();
    if (SUBMIT.test(t) && (inForm || e.tagName !== 'A') && (!out.submit || (inForm && e.type === 'submit'))) out.submit = tag();
    if (OPEN.test(t) && !out.open) {
      out.open = tag();
      // a link to a place on this same page ("#apply") opens the form by a click, not by loading the page again
      out.openHref = e.tagName === 'A' && e.href && e.href.split('#')[0] !== here && !/^javascript:/i.test(href) ? e.href : null; }
  });
  return out;
}
"""

# every button or link that could open the application form, for a site where the fixed wordings found none.
# "want" is the wording the bot learned for this site: that one comes first, whatever it says.
CANDIDATES_JS = r"""
(want) => {
  const vis = e => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e);
    return s.visibility !== 'hidden' && s.display !== 'none' && r.width > 0 && r.height > 0; };
  const YES = /bewerb|appl(y|ication)|candida|postul|sollicit|interess|interested|join (us|our|the team)|get started|start now|jetzt starten|los geht|mitmachen/i;
  const NO = /linkedin|xing|indeed|google|facebook|whatsapp|twitter|share|teilen|log ?in|sign ?(in|up)|anmeld|einlogg|regist|konto|account|alert|agent|speicher|save|merk|later|später|tipps|tips|faq|how to|process|prozess|initiativ|print|druck|pdf|refer|empfehl|cookie|datenschutz|privacy|newsletter|abonn|subscribe|all jobs|alle jobs|other jobs|weitere/i;
  let n = Date.now() % 100000 * 1000 + 700;
  const seen = new Set(), first = [], rest = [];
  const low = (want || '').toLowerCase();
  document.querySelectorAll('button, input[type=submit], input[type=button], a, [role=button]').forEach(e => {
    if (!vis(e)) return;
    const t = ((e.innerText || e.value || e.getAttribute('aria-label') || '') + '').replace(/\s+/g, ' ').replace(/[\s!.›»→>]+$/, '').replace(/^[\s›»→>]+/, '').trim();
    if (!t || t.length > 60 || seen.has(t.toLowerCase())) return;
    const href = e.tagName === 'A' ? (e.getAttribute('href') || '') : '';
    if (/^(mailto|tel):/i.test(href)) return;
    const mine = low && t.toLowerCase() === low;
    if (!mine && NO.test(t)) return;
    seen.add(t.toLowerCase());
    if (!e.dataset.jbb) e.dataset.jbb = String(++n);
    const here = location.href.split('#')[0];
    (mine ? first : rest).push({ id: e.dataset.jbb, text: t, yes: mine || YES.test(t),
      href: e.tagName === 'A' && e.href && /^http/i.test(e.href) && e.href.split('#')[0] !== here ? e.href : null });
  });
  return first.concat(rest).slice(0, 60);
}
"""


def _rank(cands, want, own=True):
    """The button learned for this site first. Then what the fixed words know - and, once the bot's own model is
    good enough, also a button they do not know when the model is sure of it; the most likely one first."""
    out = []
    for i, c in enumerate(cands):
        mine = bool(want) and c["text"].lower() == want.lower()
        s = brain.score("button", brain.button_feats(c["text"])) if own else None
        if mine or c.get("yes") or (s is not None and s >= 0.8):
            out.append((0 if mine else 1, -(s if s is not None else 0.5), i, c))
    return [c for *_, c in sorted(out, key=lambda t: t[:3])][:8]


def find_form(page, run, status=None, tried=None):
    """The fixed wordings found no way to the form. The bot tries, one after the other, what else on the page
    looks like an Apply button - first the one it learned for this site - and remembers the one behind which
    a form came up. Returns the page with the form, else None. Never logs in, never touches a captcha."""
    ctx, start = page.context, page.url
    site = db.host(start)
    want = db.recall(site, "open")[0]
    tried = tried if tried is not None else set()

    own = run.get("own_model", True)

    def none():
        if want and want.lower() in tried:
            db.improved(f"corrected: \"{want[:60]}\" does not open the form on {site} any more - forgotten, the bot looks again")
            db.forget(site, "open")   # what was learned does not work any more: the site changed
        return None
    for _ in range(5):
        try:
            cands = _rank([c for c in page.evaluate(CANDIDATES_JS, want) if c["text"].lower() not in tried], want, own)
        except Exception:
            return none()
        if not cands:
            return none()
        c = cands[0]
        tried.add(c["text"].lower())
        if c["href"] and re.search(ACCOUNT_SITES, c["href"], re.I):
            continue
        if status:
            status(f"looking for the form: trying \"{c['text'][:40]}\"")
        before, now = len(ctx.pages), page
        if own:
            try:
                brain.expect("button", c["text"].lower(), brain.button_feats(c["text"]))
            except Exception:
                pass
        try:
            if c["href"]:
                page.goto(c["href"], wait_until="domcontentloaded", timeout=45000)
            else:
                btn = page.locator(f'[data-jbb="{c["id"]}"]').first
                try:
                    btn.scroll_into_view_if_needed(timeout=3000)
                    btn.click(timeout=5000)
                except Exception:
                    btn.evaluate("e => e.click()")
            page.wait_for_timeout(3500)
            if len(ctx.pages) > before:
                now = ctx.pages[-1]
                now.wait_for_load_state("domcontentloaded")
                now.wait_for_timeout(2000)
            forms.dismiss_cookies(now)
            ok = not re.search(ACCOUNT_SITES, now.url, re.I) and has_form(forms.extract(now))
        except Exception:
            ok = False
        if own:
            try:
                brain.learn("button", c["text"].lower(), brain.button_feats(c["text"]), ok)   # every try teaches the model
            except Exception:
                pass
        if ok:
            if db.remember(site, "open", c["text"]):
                db.log(f"LEARNED: on {site} the form opens with \"{c['text'][:60]}\" - the bot found that out by itself and uses it from now on")
                db.improved(f"found by itself: on {site} the form opens with \"{c['text'][:60]}\" - pressed directly from now on")
                n = db.retry_site(site)
                if n:
                    db.log(f"{n} earlier job(s) on {site} that had no form are tried again")
                    db.improved(f"{n} earlier job(s) on {site} that had no form went back into the queue")
            else:
                db.remember(site, "open", c["text"])   # counted: it worked again
            return now
        try:   # not it: back to where the search began
            if now is not page:
                now.close()
            if page.url.split("#")[0] != start.split("#")[0]:
                page.goto(start, wait_until="domcontentloaded", timeout=45000)
                page.wait_for_timeout(2000)
                forms.dismiss_cookies(page)
        except Exception:
            return none()
    return none()


SUCCESS_RX = r"thank you|vielen dank|danke für|application (has been|was) (submitted|received|sent)|" \
             r"bewerbung (ist|wurde).{0,60}(eingegangen|gesendet|übermittelt|erhalten)|erfolgreich eingegangen|" \
             r"successfully (submitted|sent|applied)|we('| ha)ve received your application|" \
             r"haben (ihre|deine) bewerbung erhalten|everything is done|application submitted"
# the site's own words for "sending did not work, try again" - not a wrong field of yours
SITE_ERROR_RX = r"(there was an? |an? )?error (while |when )?submitting[^.\n]{0,60}|error submitting[^.\n]{0,60}|something went wrong[^.\n]{0,60}|" \
                r"ein fehler ist aufgetreten[^.\n]{0,60}|fehler beim (ab)?senden[^.\n]{0,60}|etwas ist schief ?gelaufen[^.\n]{0,60}|" \
                r"(could not|couldn'?t|unable to) (submit|send|process) your application[^.\n]{0,60}"
SUCCESS_URL = r"thank|success|/applied|confirmation|danke|applysuccess"

ERRORS_JS = r"""
() => {
  const txt = e => ((e && e.innerText) || '').replace(/\s+/g, ' ').trim();
  // a field the site marked as wrong is named by its label, not by its technical name
  const named = e => { let t = '';
    if (e.id) t = txt(document.querySelector('label[for="' + CSS.escape(e.id) + '"]'));
    if (!t) t = (e.getAttribute('aria-labelledby') || '').split(/\s+/).map(i => txt(document.getElementById(i))).filter(Boolean).join(' ');
    if (!t) t = e.getAttribute('aria-label') || txt(e.closest('label')) || txt(e.closest('fieldset') && e.closest('fieldset').querySelector('legend')) || e.getAttribute('placeholder') || '';
    return t ? 'please check: ' + t : ''; };
  const all = [...document.querySelectorAll('[role=alert], .error, [class*="error" i], [class*="invalid" i], [aria-invalid="true"]')]
    .filter(e => e.getBoundingClientRect().height > 0)
    .map(e => /^(INPUT|SELECT|TEXTAREA)$/.test(e.tagName) ? named(e) : (txt(e) || e.getAttribute('aria-label') || ''))
    .filter(t => t && t.length < 200);
  return [...new Set(all)].slice(0, 6).join(' | ');
}
"""


CLOSED_RX = r"no longer (available|accepting|open|exists?|active)|nicht mehr (verfügbar|online|aktiv|aktuell)|" \
            r"position (has been|is|was) (filled|closed)|bereits besetzt|(job|position|vacancy|posting|stelle|anzeige)[^.\n]{0,40}" \
            r"(expired|abgelaufen|was removed|has been removed|wurde entfernt|existiert nicht|does ?n[o'’]t exist)|" \
            r"could ?n[o'’]t find this job|page (was )?not found|seite (wurde )?nicht gefunden|\b404\b"
CLOSED_URL = r"[/?=]error ?page|errortype=404|/404(\b|/)|[?&]error=(404|notfound)|job-?not-?found|/expired"


def normalize(url):
    u = url.split("#")[0]
    m = re.search(r"(https?://[\w.-]+\.jobs\.personio\.(?:de|com))/job/(\d+)", u)
    if m:
        return f"{m.group(1)}/job/{m.group(2)}/apply?display=en", "personio"
    m = re.search(r"(https?://[\w.-]+\.recruitee\.com/o/[\w-]+)", u)
    if m:
        return m.group(1) + "/c/new", "recruitee"
    m = re.search(r"(https?://[\w.-]+\.teamtailor\.com/jobs/\d+[\w-]*)", u)
    if m:
        return m.group(1) + "/applications/new", "teamtailor"
    if "softgarden" in u:
        return u, "softgarden"
    return u, "generic"


HEADLINE_JS = r"""
() => { const shown = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  for (const sel of ['[role=alert], [role=status], [class*="success" i], [class*="thank" i], [class*="confirm" i]', 'h1, h2', 'h3, p']) {
    for (const e of document.querySelectorAll(sel)) { const t = (e.innerText || '').replace(/\s+/g, ' ').trim();
      if (shown(e) && t.length >= 12 && t.length <= 160) return t; } }
  return (document.body.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 120); }
"""


def is_success(page):
    try:
        body = page.evaluate("() => document.body.innerText.slice(0, 6000)")
    except Exception:
        body = ""
    if re.search(SUCCESS_RX, body, re.I) or re.search(SUCCESS_URL, page.url, re.I):
        return True
    # the words this site uses after an application went out, learned from you (see runner.learn_from_tabs)
    said = db.recall(db.host(page.url), "success")[0]
    return bool(said and said.lower() in re.sub(r"\s+", " ", body).lower())


def has_form(fields):
    kinds = [f["kind"] for f in fields]
    emailish = any(f["kind"] == "text" and (f.get("input_type") == "email" or re.search(r"e-?mail", f["label"], re.I)) for f in fields)
    return emailish or ("file" in kinds and len(fields) >= 3)


def _show(page, url, run):
    """The bot will not log in or make an account. If stuck pages are left open for you, bring this
    one up so you can apply yourself; the bot types nothing there."""
    if run.get("stuck_keep_tab"):
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
        except Exception:
            pass


def tries_of(run):
    """Setting "page_retries": how often one job is tried before the bot moves on (1-5, normally 3)."""
    try:
        return max(1, min(5, int(run.get("page_retries", 3))))
    except (TypeError, ValueError):
        return 3


def apply(page, job, profile, skills, run, status):
    """The application, started again from the job's page when the site's file server did not take the CV
    (a connection that drops). Nothing has been sent at that point."""
    tries = tries_of(run)
    for attempt in range(tries):
        try:
            return _apply(page, job, profile, skills, run, status)
        except forms.UploadStuck as e:
            if attempt == tries - 1:
                raise NeedsYou(f"{e} ({tries} tries) - check your internet connection") from None
            status(f"the site did not take the CV file (try {attempt + 1}) - opening the form again")
            page.wait_for_timeout(4000)


def _apply(page, job, profile, skills, run, status):
    """Returns ('applied'|'dry_run', note). Raises NeedAnswers / NeedsYou."""
    url, kind = normalize(job["url"])
    if re.search(ACCOUNT_SITES, url, re.I):
        _show(page, url, run)
        raise NeedsYou("this site needs an account / login - apply yourself")
    ctx = page.context
    reads_text = tailor.reads(run)
    if reads_text and not profile.get("_cv_checked") and url.rstrip("/") != job["url"].strip().rstrip("/"):
        # the bot opens the application form directly; the description of the job is on the job's own page
        try:
            page.goto(job["url"], wait_until="domcontentloaded", timeout=45000)
            page.wait_for_timeout(2500)
            forms.dismiss_cookies(page)
            if tailor.job_text(page).strip():
                profile = dict(tailor.profile_for(page, job, profile, run, skills), _cv_checked=True)
        except tailor.NotForYou:
            raise
        except Exception:
            pass
    page.goto(url, wait_until="domcontentloaded", timeout=45000)
    page.wait_for_timeout(3000)
    forms.dismiss_cookies(page)
    if not job.get("title"):
        try:
            db.set_job(job["id"], title=(page.title() or "")[:200])
        except Exception:
            pass
    body = page.evaluate("() => document.body.innerText.slice(0, 3000)")
    if (re.search(CLOSED_RX, body, re.I) or re.search(CLOSED_URL, page.url, re.I)) and len(forms.extract(page)) < 3:
        return "skipped", "job removed / closed"
    profile = tailor.profile_for(page, job, profile, run, skills)   # setting "tailor_cv": a CV for this job

    state, notes, opened = {}, [], 0
    learn, looked = run.get("self_learn", True), set()
    for step in range(10):
        fields = forms.extract(page)
        if not has_form(fields):
            b = page.evaluate(BUTTONS_JS)
            # what the bot learned for this site goes first; when the fixed wordings lead nowhere, it looks further by itself
            if learn and not looked and (db.recall(db.host(page.url), "open")[0] or opened >= 3 or not (b["open"] or b["next"])):
                found = find_form(page, run, status, looked)
                if found:
                    page = found
                    continue
            if opened >= 3:
                raise NeedsYou("could not find the application form" + (f" - this company also takes applications by e-mail: {b['mail'][:80]}" if b.get("mail") else ""))
            if not b["open"] and not b["next"]:
                if b.get("mail"):
                    raise NeedsYou(f"this company takes applications by e-mail only ({b['mail'][:80]}) - there is no form to fill; "
                                   "write to that address yourself")
                if any(f is not page.main_frame and re.search(ACCOUNT_SITES, f.url or "", re.I) for f in page.frames):
                    raise NeedsYou("this site needs an account / login - apply yourself")
                raise NeedsYou("no application form or Apply button found")
            opened += 1
            before = len(ctx.pages)
            if b["openHref"] and b["openHref"].startswith("http"):
                if re.search(ACCOUNT_SITES, b["openHref"], re.I):
                    _show(page, b["openHref"], run)
                    raise NeedsYou("apply link goes to a site that needs an account")
                page.goto(b["openHref"], wait_until="domcontentloaded", timeout=45000)
            else:
                btn = page.locator(f'[data-jbb="{b["open"] or b["next"]}"]').first
                try:
                    btn.scroll_into_view_if_needed(timeout=3000)
                    btn.click(timeout=5000)
                except Exception:   # covered by a banner or a sticky header: the click itself is what matters
                    btn.evaluate("e => e.click()")
            page.wait_for_timeout(3500)
            if len(ctx.pages) > before:  # opened in a new tab
                page = ctx.pages[-1]
                page.wait_for_load_state("domcontentloaded")
                page.wait_for_timeout(2000)
            if re.search(ACCOUNT_SITES, page.url, re.I):
                raise NeedsYou("apply link goes to a site that needs an account")
            if page.locator('input[type=password]').count() and not has_form(forms.extract(page)):
                raise NeedsYou("site asks for a login / password")
            forms.dismiss_cookies(page)
            continue

        status(f"filling form (step {step + 1})")
        notes += forms.fill(page, job["id"], profile, skills, state=state)
        page.wait_for_timeout(1200)
        notes += forms.fill(page, job["id"], profile, skills, state=state)  # some sites reset fields after uploads

        if not forms.wait_captcha(page, run.get("captcha_wait_minutes", 3), status):
            raise NeedsYou("captcha was not solved in time (form is filled - open the link and finish)")

        b = page.evaluate(BUTTONS_JS)
        if b["submit"]:
            if run.get("dry_run"):
                return "dry_run", "form filled, NOT submitted (dry run). " + "; ".join(notes)[:300]
            btn = page.locator(f'[data-jbb="{b["submit"]}"]').first
            if btn.is_disabled():
                page.wait_for_timeout(4000)
                if btn.is_disabled():
                    raise NeedsYou("submit button is disabled (missing field or captcha). " + page.evaluate(ERRORS_JS)[:200])
            before_url = page.url
            btn.click(timeout=8000)
            for attempt in range(2):
                for _ in range(8):
                    page.wait_for_timeout(1500)
                    if is_success(page):
                        try:  # the site that took the application, for the "applied where" list
                            db.set_job(job["id"], site=re.sub(r"^www\.", "", page.url.split("/")[2]))
                        except Exception:
                            pass
                        return "applied", "; ".join(notes)[:300]
                # sending the form can bring up a captcha puzzle: that one is for you, the bot only waits
                if attempt or not page.evaluate(forms.CAPTCHA_JS):
                    break
                if not forms.wait_captcha(page, run.get("captcha_wait_minutes", 3), status):
                    raise NeedsYou("a captcha came up after Submit and was not solved in time (form is filled - finish it in the tab)")
            if forms.code_step(page):
                # the site e-mailed you a code and wants it before it takes the application
                site = re.sub(r"^www\.", "", page.url.split("/")[2])
                notify.event(run, f"Security code needed: {site} e-mailed you a code for job #{job['id']} - type it on the Dashboard")
                code = forms.wait_code(page, site, run.get("code_wait_minutes", 10), status)
                if code is None:
                    raise NeedsYou("the site e-mailed you a security code and nobody typed it in time - the form is filled: type the code in the open tab and send")
                if code:
                    if not forms.type_code(page, code):
                        raise NeedsYou("could not put the security code into the page - type it in the open tab and send")
                    again = page.evaluate(BUTTONS_JS)
                    if again["submit"]:
                        page.locator(f'[data-jbb="{again["submit"]}"]').first.click(timeout=8000)
                for _ in range(14):
                    page.wait_for_timeout(1500)
                    if is_success(page):
                        try:
                            db.set_job(job["id"], site=re.sub(r"^www\.", "", page.url.split("/")[2]))
                        except Exception:
                            pass
                        return "applied", ("; ".join(notes) + "; security code entered")[:300]
                raise NeedsYou("the security code was typed in but the site did not confirm (wrong or old code?) - look at the open tab: " + page.evaluate(ERRORS_JS)[:160])
            err = page.evaluate(ERRORS_JS)
            body = page.evaluate("() => document.body.innerText.slice(-6000)")
            m = re.search(SITE_ERROR_RX, err + " \n" + body, re.I)
            if m:
                # the site itself says that sending went wrong and to try again: once more, after a pause
                said = re.sub(r"\s+", " ", m.group(0))[:120]
                status("the site reported an error while sending - trying once more")
                page.wait_for_timeout(8000)
                again = page.evaluate(BUTTONS_JS)
                if again["submit"]:
                    try:
                        page.locator(f'[data-jbb="{again["submit"]}"]').first.click(timeout=8000)
                    except Exception:
                        pass
                    for _ in range(10):
                        page.wait_for_timeout(1500)
                        if is_success(page):
                            return "applied", ("; ".join(notes) + "; sent at the second try")[:300]
                raise NeedsYou(f"the site answered with an error of its own when the application was sent (\"{said}\") - tried twice. "
                               "The form is filled: press Send yourself in the open tab")
            if page.url != before_url and not err:
                continue  # multi-step form that used a submit-looking button
            if re.search(r"already (applied|entered|exists)|bereits beworben", err, re.I):
                return "applied", "site says you already applied"
            if not err:
                # nothing says it was sent, nothing says what is wrong: usually a hidden check of the site (captcha)
                raise NeedsYou("Send was clicked but the site did not confirm, so it is probably NOT sent - "
                               "look at the open tab: if the form (or a captcha) is still there, send it yourself")
            raise NeedsYou("form was not accepted: " + err[:250])
        if b["next"]:
            page.locator(f'[data-jbb="{b["next"]}"]').first.click(timeout=8000)
            page.wait_for_timeout(2500)
            continue
        raise NeedsYou("no submit button found")
    raise NeedsYou("form has too many steps")
