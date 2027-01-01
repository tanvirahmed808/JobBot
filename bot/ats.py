"""Apply on company / ATS career pages (Personio, Recruitee, Softgarden, Teamtailor, generic)."""
import re

from . import accounts, answers, brain, db, forms, notify
from . import tailor
from .forms import NeedAnswers, NeedsYou  # noqa: F401  (re-exported)

# sites that force an account, password or e-mail login link: the bot will not create accounts
ACCOUNT_SITES = r"myworkdayjobs|workday\.com|successfactors|avature\.net|taleo|icims\.com|oraclecloud|" \
                r"join\.com|smartrecruiters\.com/.*/login|brassring|jobvite\.com/.*/login|hr\.cloud\.sap|talentcommunity/apply|" \
                r"instaffo\.com|empion\.io|talenthop\.com|remotehunter\.com|fetchjobs\.co|/apply-with-ai/"

# what a page says when it is not the form's fault that there is none
ROBOT_FRAMES = r"captcha-delivery\.com|challenges\.cloudflare\.com|geo\.captcha|perimeterx|px-captcha|hcaptcha\.com/captcha"
ROBOT_TEXT = r"you have been blocked|verify (that )?you are (a )?human|are you a robot|checking your browser|pardon our interruption|" \
             r"unusual traffic|access denied|security check\b.{0,40}support id|bitte bestätigen sie, dass sie kein roboter"
ACCOUNT_HTML = r"successfactors|jobs2web|rmkcdn|talentcommunity/apply"
ACCOUNT_TEXT = r"(create|sign up for) an account to apply|log ?in to apply|sign in to apply|register to apply|(konto|profil) erstellen, um|" \
               r"melde dich an, um dich zu bewerben|registriere dich, um dich zu bewerben|zum bewerben (anmelden|registrieren)"


NOT_A_FORM_FRAME = r"recaptcha|hcaptcha|captcha|consent|cookie|usercentrics|onetrust|googletagmanager|google\.com/maps|doubleclick|youtube|vimeo|" \
                   r"facebook|twitter|linkedin\.com|snapchat|tiktok|hotjar|intercom|zendesk|chat|analytics|about:blank|" \
                   r"sibforms|brevo|pardot|mailchimp|list-manage|cleverreach|newsletter|hsforms|hubspot|klaviyo|rapidmail|getresponse|calendly"


def framed_form(page):
    """Many company sites show the application form of their applicant system inside a frame. The bot reads the page
    itself, not frames - so it goes to the frame's own address, where the same form is the page. Returns that address."""
    for f in page.frames:
        u = f.url or ""
        if f is page.main_frame or not u.startswith("http") or re.search(NOT_A_FORM_FRAME, u, re.I) or re.search(ACCOUNT_SITES, u, re.I):
            continue
        try:
            if f.evaluate("""() => { const shown = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
                    const all = [...document.querySelectorAll('input:not([type=hidden]), textarea, select')].filter(shown);
                    return !document.querySelector('input[type=password]') && ((all.some(e => e.type === 'email') && all.length >= 4) || (!!document.querySelector('input[type=file]') && all.length >= 3)); }"""):
                return u
        except Exception:
            continue
    return None


def _login_page(page):
    """A password box that can be seen, no upload and only a few boxes: the page is a login or a sign-up, not an
    application form (an application form that also offers to set a password has the CV upload and many more boxes)."""
    try:
        return bool(page.evaluate("""() => { const shown = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
            const pw = [...document.querySelectorAll('input[type=password]')].filter(shown);
            if (!pw.length) {
                // a login in two steps asks for the e-mail alone first ("Sign in - Email - Continue"): not an application form either
                const all = [...document.querySelectorAll('input:not([type=hidden]):not([type=checkbox]):not([type=radio]):not([type=submit]):not([type=button]), textarea, select')].filter(shown);
                if (!all.length || all.length > 2 || document.querySelector('input[type=file]')) return false;
                if (!all.some(e => e.type === 'email' || /e-?mail|user/i.test([e.name, e.id, e.placeholder, e.autocomplete, e.getAttribute('aria-label') || '', e.labels && e.labels[0] ? e.labels[0].innerText : ''].join(' ')))) return false;
                const LOGIN = /^(sign ?in|log ?in|login|anmelden|einloggen|se connecter|connexion|welcome back)\\b.{0,40}$/i;
                const said = [...document.querySelectorAll('h1, h2, h3, h4, legend, button, input[type=submit], [role=heading]')].filter(shown).map(e => (e.innerText || e.value || '').trim());
                const apply = said.some(t => /^(submit|send)\\b|application|bewerbung (ab)?senden|^bewerben$|^apply\\b/i.test(t));
                return !apply && (/[\\/.](login|signin|sign-in|log-in|sso|auth)([\\/?#.]|$)/i.test(location.href.split('?')[0]) || said.some(t => LOGIN.test(t)));
            }
            const box = pw[0].closest('form') || document;
            return !box.querySelector('input[type=file]') && [...box.querySelectorAll('input:not([type=hidden]):not([type=checkbox]):not([type=radio]):not([type=submit]), textarea, select')].filter(shown).length <= 7; }"""))
    except Exception:
        return False


def why_no_form(page):
    """No form and no way to one. Before the bot says "no form found": is it a robot check, or a site that only takes
    applications from people with an account? Then that is what the job's note says - it is the truth, it is what
    you can act on, and the bot's own model learns the right thing about such sites. Returns the note or None."""
    try:
        body = page.evaluate("() => document.body.innerText.slice(0, 4000)")
        html = page.content()[:600000]
    except Exception:
        return None
    frames = " ".join(f.url or "" for f in page.frames if f is not page.main_frame)
    if re.search(ROBOT_FRAMES, frames + " " + page.url, re.I) or (len(body) < 1500 and re.search(ROBOT_TEXT, body, re.I)):
        return "the site shows a robot check (captcha) before it shows the job - open the link yourself"
    if re.search(ACCOUNT_SITES, page.url, re.I) or re.search(ACCOUNT_SITES, frames, re.I) or re.search(ACCOUNT_HTML, html, re.I) or re.search(ACCOUNT_TEXT, body, re.I):
        return "this site needs an account / login - apply yourself"
    return None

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
  const YES = /bewerb|appl(y|ication)|candida|postul|sollicit|interess|interested|join (us|our|the team)|get started|start now|jetzt starten|los geht|mitmachen|formular (laden|öffnen|anzeigen)|load (the )?form|open (the )?form/i;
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
                brain.expect("button", site + "|" + c["text"].lower(), brain.button_feats(c["text"]))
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
            ok = not re.search(ACCOUNT_SITES, now.url, re.I) and (has_form(forms.extract(now)) or bool(framed_form(now)))
            if not ok and not re.search(ACCOUNT_SITES, now.url, re.I) and not now.locator("input[type=password]").count():
                # one step further: the page behind it has an Apply button of its own
                nxt = now.evaluate(BUTTONS_JS)
                if nxt["open"] and not (nxt["openHref"] and re.search(ACCOUNT_SITES, nxt["openHref"], re.I)):
                    if nxt["openHref"]:
                        now.goto(nxt["openHref"], wait_until="domcontentloaded", timeout=45000)
                    else:
                        now.locator(f'[data-jbb="{nxt["open"]}"]').first.evaluate("e => e.click()")
                    now.wait_for_timeout(3500)
                    if len(ctx.pages) > before + (now is not page):
                        now = ctx.pages[-1]
                        now.wait_for_load_state("domcontentloaded")
                        now.wait_for_timeout(2000)
                    forms.dismiss_cookies(now)
                    ok = not re.search(ACCOUNT_SITES, now.url, re.I) and has_form(forms.extract(now))
        except Exception:
            ok = False
        if own:
            # every try teaches the model - one example per site and wording. A button that led to a login or a robot
            # check is no example of a wrong button: it was the right one, the site just wants more
            try:
                walled = not ok and (re.search(ACCOUNT_SITES, now.url, re.I) or _login_page(now) or bool(why_no_form(now)))
            except Exception:
                walled = True
            try:
                if not walled:
                    brain.learn("button", site + "|" + c["text"].lower(), brain.button_feats(c["text"]), ok)
            except Exception:
                pass
        if ok:
            if db.remember(site, "open", c["text"]):
                db.log(f"LEARNED: on {site} the form opens with \"{c['text'][:60]}\" - the bot found that out by itself and uses it from now on")
                db.improved(f"found by itself: on {site} the form opens with \"{c['text'][:60]}\" - pressed directly from now on")
                n = db.retry_site(site)
                if n:
                    db.log(f"{n} earlier job(s) on {site} wait for you because no form was found - the bot can open it now: \"Try again\" on the Dashboard")
                    db.improved(f"{n} earlier job(s) on {site} can go through now - press \"Try again\" for them (the bot does not re-send by itself what you may have sent by hand)")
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
                r"(could not|couldn'?t|unable to) (submit|send|process) your application[^.\n]{0,60}|" \
                r"das hat nicht geklappt[^|\n]{0,60}|aufgrund eines technischen fehlers[^|\n]{0,80}|technischer fehler[^|\n]{0,60}|" \
                r"bitte versuche?n? (sie )?es (später|erneut|noch ?mal)[^|\n]{0,40}|please try again later[^|\n]{0,40}"

MISSING_RX = [r"missing entry for required field:\s*(.+)", r"^please check:\s*(.+)", r"^(.{3,160}?)\s*\*?\s*(?:ist )?(?:erforderlich|ein pflichtfeld|is required|is a required field)\.?$",
              r"bitte (?:füllen sie|fülle) (?:das feld )?[\"„“']?(.+?)[\"“”']? aus", r"^(?:the field )?[\"“'](.+?)[\"”'] (?:is required|must be filled)"]


def missing_fields(err):
    """The fields a site names when it turns a form down ("Missing entry for required field: Place of Residence",
    "Wie hast Du von diesem Job erfahren?* erforderlich"): their labels, as the site wrote them."""
    out = []
    for part in (err or "").split(" | "):
        part = part.strip()
        for rx in MISSING_RX:
            m = re.search(rx, part, re.I)
            if not m:
                continue
            label = m.group(1).strip(" *:.")
            if (3 <= len(label) <= 200 and not re.search(r"^(this|dieses|das) (field|feld)|lebenslauf|\bcv\b|resume|anschreiben|cover|upload|datei|\bfile\b|captcha|e-?mail|passwor", label, re.I)
                    and label.lower() not in [o.lower() for o in out]):
                out.append(label)
            break
    return out[:6]


def ask_missing(err, job, profile, skills):
    """A site turned the form down and named fields. Those the bot has no answer for become questions for you: with
    your answer the job is tried again by itself, and the answer is there for every later form. Returns the question ids."""
    qids, names = [], []
    for label in missing_fields(err):
        try:
            if answers.decide({"kind": "text", "label": label, "options": []}, profile, skills) is not None:
                continue   # the answer is there - putting it into this form is what failed: that one stays with you
        except Exception:
            continue
        qids.append(db.ask(label, "text", [], job["id"]))
        names.append(label)
    if qids:
        db.improved("the site turned the form down and named what is missing: " + "; ".join(f"\"{n[:70]}\"" for n in names) +
                    " - asked as a question now instead of leaving the whole form to you. With your answer the job is tried again by itself", job["id"])
    return qids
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


# a form whose Send button has a wording the fixed rules do not know: the ONE submit button of the form that holds
# the e-mail field - never a button that cancels, goes back, searches or logs in. "want" = the wording learned for this site.
SEND_JS = r"""
(want) => {
  const vis = e => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e);
    return s.visibility !== 'hidden' && s.display !== 'none' && r.width > 0 && r.height > 0; };
  const NO = /cancel|abbrech|zurück|back|reset|zurücksetzen|löschen|delete|clear|search|suche|log ?in|sign ?in|anmeld|upload|hochladen|browse|durchsuchen|add |hinzufügen|remove|entfernen|save|speichern|draft|entwurf|linkedin|xing|import|autofill|parse|subscribe|abonn|newsletter|sign ?up|regist|alert|benachrichtig|notify/i;
  const mail = [...document.querySelectorAll('input[type=email], input[name*="mail" i], input[id*="mail" i]')].find(vis);
  const form = mail && mail.closest('form');
  if (!form) return null;
  // the application form itself: it has the upload, or several boxes - a newsletter box in the footer has neither
  if (!form.querySelector('input[type=file]') && [...form.querySelectorAll('input:not([type=hidden]), textarea, select')].filter(vis).length < 4) return null;
  const text = e => ((e.innerText || e.value || e.getAttribute('aria-label') || '') + '').replace(/\s+/g, ' ').replace(/[\s!.›»→>]+$/, '').trim();
  const all = [...form.querySelectorAll('button, input[type=submit]')].filter(e => vis(e) && (e.type || '').toLowerCase() === 'submit' && text(e) && text(e).length <= 50 && !NO.test(text(e)));
  const mine = want ? all.filter(e => text(e).toLowerCase() === want.toLowerCase()) : [];
  const pick = mine.length ? mine : all;
  if (pick.length !== 1) return null;
  if (!pick[0].dataset.jbb) pick[0].dataset.jbb = String(Date.now() % 100000 * 1000 + 900);
  return { id: pick[0].dataset.jbb, text: text(pick[0]) };
}
"""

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
    # the words this site uses after an application went out, learned from you (see runner.learn_from_tabs) -
    # only with the form gone: a headline that is also there while the form is open says nothing
    said = db.recall(db.host(page.url), "success")[0]
    if not (said and said.lower() in re.sub(r"\s+", " ", body).lower()):
        return False
    try:
        return not has_form(forms.extract(page))
    except Exception:
        return False


def sent(page, before):
    """After Send: does the site confirm it? before = is_success() of the page BEFORE the click. A form page that
    carries "thank you" or "success" in its text or address from the start (a "Customer Success Manager" job,
    "Vielen Dank für dein Interesse") confirms nothing by that - there only the form being gone counts."""
    if not is_success(page):
        return False
    if not before:
        return True
    try:
        return not has_form(forms.extract(page))
    except Exception:
        return False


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
    """Setting "page_retries": how often one job is tried before the bot moves on (1-5, normally 2)."""
    try:
        return max(1, min(5, int(run.get("page_retries", 2))))
    except (TypeError, ValueError):
        return 2


def apply(page, job, profile, skills, run, status):
    """The application, started again from the job's page when the site's file server did not take the CV
    (a connection that drops). Nothing has been sent at that point."""
    asked = str(job.get("note") or "").strip()      # sent back by you, or answered: always opened
    make = bool(run.get("make_accounts")) and not run.get("dry_run")
    wall = None if asked or job.get("source") == "manual" else db.wall(job["url"], job["id"], make)
    if wall:
        raise forms.SiteClosed(f"{wall[1][:200]} ({db.NOT_OPENED}{wall[0]})", wall[0])
    tries = tries_of(run)
    for attempt in range(tries):
        try:
            return _apply(page, job, profile, skills, run, status)
        except forms.UploadStuck as e:
            if attempt == tries - 1:
                raise NeedsYou(f"{e} ({tries} tries) - check your internet connection, or attach the file yourself in the open tab") from None
            status(f"the site did not take the CV file (try {attempt + 1}) - opening the form again")
            page.wait_for_timeout(4000)


def _apply(page, job, profile, skills, run, status):
    """Returns ('applied'|'dry_run', note). Raises NeedAnswers / NeedsYou."""
    url, kind = normalize(job["url"])
    make = bool(run.get("make_accounts")) and not run.get("dry_run")   # setting: the bot makes and uses an account for you where a site wants one
    if re.search(ACCOUNT_SITES, url, re.I) and not make:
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
    there, system = normalize(page.url)
    if system in ("personio", "recruitee", "teamtailor") and kind == "generic" and there.split("?")[0] != page.url.split("?")[0]:
        # the link of another site led to a job page of a system the bot knows: straight to its form
        url, kind = there, system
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
    title = (job.get("title") or "").strip()
    if title and not re.match(r"https?://", title) and (job.get("source") or "") != "manual":
        profile = dict(profile, _job_title=title[:150])   # for "Which position are you applying for?"

    state, notes, opened = {}, [], 0
    learn, looked, entered, hopped, waited, pressed = run.get("self_learn", True), set(), 0, set(), False, None
    same = {}   # how often the same page with the same fields came up
    sent_once, sent_labels = False, set()   # Send was clicked already: after that the bot never starts the application a second time
    for step in range(12):
        if make and entered < 3 and _login_page(page):
            # a login or a sign-up stands before the form: the bot uses (or makes) your account for this site
            entered += 1
            page = accounts.enter(page, profile, run, status)
            if not has_form(forms.extract(page)):
                page.goto(url, wait_until="domcontentloaded", timeout=45000)   # back to the job, logged in now
                page.wait_for_timeout(3000)
                forms.dismiss_cookies(page)
            continue
        if not make and _login_page(page):
            # a login is not an application form: the bot does not fill it in (and never types a password without the setting)
            raise NeedsYou("site asks for a login / password")
        fields = forms.extract(page)
        if not has_form(fields) and not waited:
            # a form that is built a moment after the page ("Das Formular wird geladen ..."): look once more before deciding
            waited = True
            try:
                late = re.search(r"wird geladen|loading|lädt|einen moment|please wait", page.evaluate("() => document.body.innerText.slice(0, 3000)"), re.I)
            except Exception:
                late = None
            if late or len(page.frames) > 1:
                page.wait_for_timeout(5000)
                fields = forms.extract(page)
        if pressed and has_form(fields) and run.get("own_model", True):
            # the button the fixed rules pressed did open the form: one more real example for the bot's own model
            try:
                brain.learn("button", db.host(url) + "|" + pressed.lower(), brain.button_feats(pressed), 1)
            except Exception:
                pass
        pressed = None
        if sent_once and has_form(fields):
            here = {f["label"] for f in fields if f.get("label")}
            if here and len(here & sent_labels) >= 0.6 * len(here):
                # not a next step: the same form again, after Send and without a word from the site
                raise NeedsYou("Send was clicked and the site shows the same form again without saying whether it took the application - "
                               "it may be sent. Look at the open tab (and your e-mail) before you send it again")
        if sent_once and not has_form(fields):
            raise NeedsYou("Send was clicked and the site went on to another page without saying that it took the application - "
                           "it is probably sent. Look at the open tab (and your e-mail) before you send it again")
        if not has_form(fields):
            b0 = page.evaluate(BUTTONS_JS)
            inside = framed_form(page) if (opened or not (b0["open"] or b0["next"])) else None
            if inside and inside not in hopped:
                hopped.add(inside)
                status("the form is inside a frame - opening it directly")
                page.goto(inside, wait_until="domcontentloaded", timeout=45000)
                page.wait_for_timeout(3000)
                forms.dismiss_cookies(page)
                continue
        if not has_form(fields):
            b = page.evaluate(BUTTONS_JS)
            # what the bot learned for this site goes first; when the fixed wordings lead nowhere, it looks further by itself
            if learn and not looked and (db.recall(db.host(page.url), "open")[0] or opened >= 3 or not (b["open"] or b["next"])):
                found = find_form(page, run, status, looked)
                if found:
                    page = found
                    continue
            reason = why_no_form(page) if (opened >= 3 or not (b["open"] or b["next"])) else None
            if make and entered < 3 and reason and "account" in reason:
                entered += 1
                page = accounts.enter(page, profile, run, status)
                page.goto(url, wait_until="domcontentloaded", timeout=45000)
                page.wait_for_timeout(3000)
                forms.dismiss_cookies(page)
                opened = 0
                continue
            if opened >= 3:
                raise NeedsYou(why_no_form(page) or "could not find the application form" + (f" - this company also takes applications by e-mail: {b['mail'][:80]}" if b.get("mail") else ""))
            if not b["open"] and not b["next"]:
                if b.get("mail"):
                    raise NeedsYou(f"this company takes applications by e-mail only ({b['mail'][:80]}) - there is no form to fill; "
                                   "write to that address yourself")
                raise NeedsYou(why_no_form(page) or "no application form or Apply button found")
            opened += 1
            before = len(ctx.pages)
            if b["openHref"] and b["openHref"].startswith("http"):
                if re.search(ACCOUNT_SITES, b["openHref"], re.I) and not make:
                    _show(page, b["openHref"], run)
                    raise NeedsYou("apply link goes to a site that needs an account")
                page.goto(b["openHref"], wait_until="domcontentloaded", timeout=45000)
            else:
                btn = page.locator(f'[data-jbb="{b["open"] or b["next"]}"]').first
                try:
                    pressed = re.sub(r"\s+", " ", btn.inner_text(timeout=2000) or "").strip(" !.›»→>")[:60] if b["open"] else None
                except Exception:
                    pressed = None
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
            if re.search(ACCOUNT_SITES, page.url, re.I) and not make:
                raise NeedsYou("apply link goes to a site that needs an account")
            if page.locator('input[type=password]').count() and not has_form(forms.extract(page)) and not make:
                raise NeedsYou("site asks for a login / password")
            forms.dismiss_cookies(page)
            continue

        sig = (page.url.split("#")[0], tuple(sorted(f.get("label") or "" for f in fields)))
        same[sig] = same.get(sig, 0) + 1
        if same[sig] > 2:
            # the button was pressed twice and the same page is still there: pressing it ten times more only annoys the site
            raise NeedsYou("stuck on the same page: its button was pressed twice and the form did not go on - look at the open tab. " + page.evaluate(ERRORS_JS)[:160])
        status(f"filling form (step {step + 1})")
        notes += forms.fill(page, job["id"], profile, skills, state=state)
        page.wait_for_timeout(1200)
        notes += forms.fill(page, job["id"], profile, skills, state=state)  # some sites reset fields after uploads

        if not forms.wait_captcha(page, run.get("captcha_wait_minutes", 3), status):
            raise NeedsYou("captcha was not solved in time (form is filled - open the link and finish)")

        b = page.evaluate(BUTTONS_JS)
        sent_with = None
        if not b["submit"] and not b["next"] and learn:
            # no Send button by the fixed wordings: the one submit button of the form itself, remembered for this site once it worked
            try:
                alt = page.evaluate(SEND_JS, db.recall(db.host(page.url), "send")[0])
            except Exception:
                alt = None
            if alt:
                b["submit"], sent_with = alt["id"], alt["text"]
        if b["submit"]:
            if run.get("dry_run"):
                return "dry_run", "form filled, NOT submitted (dry run). " + "; ".join(notes)[:300]
            btn = page.locator(f'[data-jbb="{b["submit"]}"]').first
            if btn.is_disabled():
                page.wait_for_timeout(4000)
                if btn.is_disabled():
                    raise NeedsYou("submit button is disabled (missing field or captcha). " + page.evaluate(ERRORS_JS)[:200])
            before_url, before_ok = page.url, is_success(page)
            try:
                before_body = page.evaluate("() => document.body.innerText.slice(-6000)")
            except Exception:
                before_body = ""
            btn.click(timeout=8000)
            sent_once, sent_labels = True, {f["label"] for f in fields if f.get("label")}
            for attempt in range(2):
                for _ in range(8):
                    page.wait_for_timeout(1500)
                    if sent(page, before_ok):
                        try:  # the site that took the application, for the "applied where" list
                            db.set_job(job["id"], site=re.sub(r"^www\.", "", page.url.split("/")[2]))
                        except Exception:
                            pass
                        if sent_with and db.remember(db.host(before_url), "send", sent_with):
                            db.log(f"LEARNED: on {db.host(before_url)} the form is sent with \"{sent_with}\" - the bot found that out by itself")
                            db.improved(f"found by itself: on {db.host(before_url)} the form is sent with \"{sent_with}\" - no fixed rule knew that wording")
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
                    if sent(page, before_ok):
                        try:
                            db.set_job(job["id"], site=re.sub(r"^www\.", "", page.url.split("/")[2]))
                        except Exception:
                            pass
                        return "applied", ("; ".join(notes) + "; security code entered")[:300]
                raise NeedsYou("the security code was typed in but the site did not confirm (wrong or old code?) - look at the open tab: " + page.evaluate(ERRORS_JS)[:160])
            err = page.evaluate(ERRORS_JS)
            if learn and err:
                qids = ask_missing(err, job, profile, skills)
                if qids:
                    raise NeedAnswers(qids)
            body = page.evaluate("() => document.body.innerText.slice(-6000)")
            m = None if missing_fields(err) else re.search(SITE_ERROR_RX, err, re.I)
            if not m and not missing_fields(err):
                m = re.search(SITE_ERROR_RX, body, re.I)
                if m and m.group(0) in before_body:
                    m = None   # it stood there before Send was clicked (a help text, the footer): not an answer to it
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
                        if sent(page, before_ok):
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
