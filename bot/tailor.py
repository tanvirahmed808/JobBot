"""A CV for one job: YOUR CV, unchanged, with one page in front of it that lists the skills of yours the
job asks for, with the years from your Skills list.

Nothing is written that you did not enter yourself: a skill is listed only when it is in your Skills list
AND the text of the job names it. No AI, nothing is sent anywhere. Switched on with the run setting
"tailor_cv"; when it is off, or the job text names fewer than two of your skills, or anything goes wrong,
the usual CV is used.
"""
import io
import os
import re

from . import db

MIN_SKILLS = 2      # one matching skill is not worth a page
MAX_SKILLS = 14     # what fits on the page

# The text of the job: the description only. Not the rest of the page - menus, cookie notes, the application
# form's own questions and lists of other jobs name skills too, and they are not what this job asks for.
JOB_TEXT_JS = r"""
(linkedin) => {
  if (linkedin) {
    let box = document.querySelector('#job-details') || document.querySelector('.jobs-description__content, .jobs-description, .jobs-box__html-content');
    if (!box) {
      const h = [...document.querySelectorAll('h2, h3')].find(h => /^(About the job|Info zum Jobangebot|Über den Job|Über die Stelle)/i.test((h.innerText || '').trim()));
      box = h && (h.closest('section, article') || (h.parentElement && h.parentElement.parentElement));
    }
    return box ? (box.innerText || '').slice(0, 60000) : '';
  }
  const plain = html => { let t = html || ''; for (let i = 0; i < 2 && /<\w|&lt;|&amp;/.test(t); i++) t = new DOMParser().parseFromString(t, 'text/html').body.textContent || ''; return t; };
  // 1) the job as the page describes it for search engines
  for (const sc of document.querySelectorAll('script[type="application/ld+json"]')) {
    try {
      const d = JSON.parse(sc.textContent), list = Array.isArray(d) ? d : (d['@graph'] || [d]);
      const j = list.find(x => x && /JobPosting/i.test([].concat(x['@type'] || []).join(' ')));
      const t = j ? plain(String(j.description || '')).trim() : '';
      if (t.length > 200) return ((j.title || '') + '\n' + t).slice(0, 60000);
    } catch (e) {}
  }
  // 2) the description block, else the main part of the page, else the page - without what is not the job
  const pick = document.querySelector('[itemprop="description"], [data-qa="job-description"], [class*="job-description"], [class*="jobDescription"], [class*="job_description"], [id*="job-description"], [id*="jobDescription"], [class*="posting-description"]')
    || document.querySelector('main, [role=main], article') || document.body;
  if (!pick) return '';
  const copy = pick.cloneNode(true);
  copy.querySelectorAll('nav, header, footer, aside, form, dialog, script, style, noscript, template, select, [role=dialog], [role=navigation], [role=banner], [role=contentinfo], [class*="cookie" i], [id*="cookie" i], [class*="consent" i], [id*="consent" i], [class*="similar" i], [class*="related" i], [class*="recommend" i], [class*="other-jobs" i], [class*="more-jobs" i]').forEach(e => e.remove());
  // lists that are only links: menus, other jobs
  copy.querySelectorAll('ul, ol').forEach(l => { const items = [...l.children];
    if (items.length >= 2 && items.every(li => { const a = li.querySelector('a'); return a && (a.textContent || '').trim().length >= (li.textContent || '').trim().length * 0.8; })) l.remove(); });
  // "Similar jobs" and what follows it in its box
  copy.querySelectorAll('h1, h2, h3, h4, h5').forEach(h => {
    if (/^(similar|related|other|more|further|weitere|ähnliche|andere)\b.{0,20}\b(jobs?|positions?|stellen\w*|roles|openings|vacancies|angebote)/i.test((h.textContent || '').trim())) {
      let n = h; while (n) { const x = n.nextElementSibling; n.remove(); n = x; } } });
  const out = [], w = document.createTreeWalker(copy, NodeFilter.SHOW_TEXT);
  while (w.nextNode()) out.push(w.currentNode.nodeValue);
  const text = out.join(' ').replace(/[ \t\r\f\v]+/g, ' ').trim();
  return text.slice(0, 60000);
}
"""


def job_text(page, linkedin=False):
    try:
        return page.evaluate(JOB_TEXT_JS, linkedin) or ""
    except Exception:
        return ""


def _years(v):
    try:
        return max(0.0, float(v))
    except (TypeError, ValueError):
        return 0.0


# Other ways a job text writes a skill of yours. Only spellings of the skill itself: no other products ("GitHub" is
# not Git, "Jenkins" is not CI/CD) and no ordinary words ("the rest", "this spring", "a node").
SPELLINGS = {
    "rest api": r"rest(?:ful)?[ -]?apis?|rest[ -]?(?:services?|schnittstellen?)",
    "node.js": r"node\.?js", "react": r"React(?:\.?js| Native)?|REACT", "vue": r"vue(?:\.?js)?", "angular": r"angular(?:js)?",
    "next.js": r"next\.?js", "postgresql": r"postgres(?:ql)?", "kubernetes": r"kubernetes|k8s", "ci/cd": r"ci ?/ ?cd",
    "asp.net": r"asp\.net", ".net": r"\.net|dotnet", "elasticsearch": r"elastic ?search", "unit testing": r"unit[- ]?test(?:s|ing)?",
    "aws": r"aws|amazon web services", "gcp": r"gcp|google cloud(?: platform)?", "sql server": r"(?:ms |microsoft )?sql server|mssql",
    "entity framework": r"entity framework|ef core", "microservices": r"micro-?services?", "go": r"golang",
    "power bi": r"power ?bi", "html": r"html5?", "css": r"css3?", "ruby": r"ruby(?: on rails)?",
    "machine learning": r"machine learning|maschinelles lernen",
}
# names that are also ordinary words: only as a name, with its capital ("React", not "react quickly")
CASED = {"react", "excel", "swift", "rust", "flask", "spark", "word", "access", "unity", "spring", "rails", "dart", "chef",
         "puppet", "ant", "express", "ember", "backbone", "outlook", "teams", "notion", "slack", "confluence", "sage"}
NOT_WANTED = re.compile(r"\b(?:no|not|kein\w*|ohne|without|nicht)\s+(?:\w+\s+){0,2}$", re.I)   # "Bitte kein Java"


def _named(name, text):
    """Does the job text name this skill?"""
    low = name.lower()
    pats = [(SPELLINGS[low], low != "react")] if low in SPELLINGS else []
    if low in CASED:
        pats.append((re.escape(name[:1].upper() + name[1:].lower()) + "|" + re.escape(name.upper()), False))
    elif len(name) >= 3 or not name.isalpha():     # "C", "R", "Go" as bare words mean too many other things
        pats.append((re.escape(name), True))
    for pat, any_case in pats:
        for m in re.finditer(r"(?<![\w#+.])(?:" + pat + r")(?![\w#+])", text, re.I if any_case else 0):
            if not NOT_WANTED.search(text[max(0, m.start() - 40):m.start()]):
                return True
    return False


def matching(text, skills):
    """[(skill, years)] for the skills of YOUR list that the job text names, most experience first."""
    rows = []
    for k, v in (skills or {}).items():
        name = str(k).strip()
        if name and _named(name, text):
            rows.append((name, _years(v)))
    return sorted(rows, key=lambda r: (-r[1], r[0].lower()))


def _experience(years):
    if years <= 0:
        return ""
    if years < 1:
        return "under 1 year"
    n = int(years) if float(years).is_integer() else round(years, 1)
    return f"{n} year" + ("" if n == 1 else "s")


def _clean(s, limit):
    return re.sub(r"\s+", " ", str(s or "")).strip()[:limit]


def _cover_page(size, profile, job, rows):
    """One PDF page (bytes) in the size of the CV's own pages."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen import canvas
    font, bold = "Helvetica", "Helvetica-Bold"
    try:  # a font that knows every letter (ä, ö, ü, ł ...), where Windows has one
        fonts = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
        if "JB-Regular" not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont("JB-Regular", os.path.join(fonts, "arial.ttf")))
            pdfmetrics.registerFont(TTFont("JB-Bold", os.path.join(fonts, "arialbd.ttf")))
        font, bold = "JB-Regular", "JB-Bold"
    except Exception:
        pass
    safe = (lambda s: s) if font != "Helvetica" else (lambda s: s.encode("latin-1", "replace").decode("latin-1"))
    w, h = size
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(w, h))
    left, right, y = 56, w - 56, h - 72

    def line(text, f, pt, gap, grey=0.0):
        nonlocal y
        text = safe(text)
        while pdfmetrics.stringWidth(text, f, pt) > right - left and len(text) > 4:
            text = text[:-4] + "…" if font != "Helvetica" else text[:-4] + "..."
        c.setFont(f, pt); c.setFillGray(grey); c.drawString(left, y, text); y -= gap

    name = _clean(f"{profile.get('first_name', '')} {profile.get('last_name', '')}", 80) or "Curriculum vitae"
    line(name, bold, 20, 20)
    contact = [_clean(profile.get(k), 60) for k in ("email", "phone")]
    place = ", ".join(x for x in (_clean(profile.get("city"), 40), _clean(profile.get("country"), 40)) if x)
    parts = [x for x in contact + [place, _clean(profile.get("linkedin"), 120)] if x]
    while parts:   # as many as fit on one line; what does not fit goes on the next, nothing is cut off
        n = len(parts)
        while n > 1 and pdfmetrics.stringWidth(safe("  ·  ".join(parts[:n])), font, 9.5) > right - left:
            n -= 1
        line("  ·  ".join(parts[:n]), font, 9.5, 13 if parts[n:] else 16, 0.35)
        parts = parts[n:]
    c.setStrokeGray(0.75); c.line(left, y + 4, right, y + 4); y -= 26

    line("Skills for this position", bold, 15, 20)
    # a link you added yourself has the browser tab's title ("Careers - Acme - Developer | Apply now"), not the position
    title = "" if str(job.get("source") or "") == "manual" else \
        _clean(re.split(r"\s+[|\u2013\u2014-]\s+(?:Jobs? at|Careers?|Karriere)\b", _clean(job.get("title"), 200))[0].split(" | ")[0], 90)
    company = _clean(job.get("company"), 60)
    role = " at ".join(x for x in (title, company) if x) if title else company
    if role:
        line(role, font, 11, 18, 0.25)
    y -= 6
    line("The description of this position names the following skills.", font, 10.5, 15, 0.15)
    line("My experience with each of them:", font, 10.5, 24, 0.15)

    c.setFont(bold, 10); c.setFillGray(0.35)
    c.drawString(left, y, "Skill"); c.drawString(left + 260, y, "Experience"); y -= 6
    c.setStrokeGray(0.75); c.line(left, y, right, y); y -= 17
    for skill, years in rows:
        c.setFont(bold, 11); c.setFillGray(0.0); c.drawString(left, y, safe(_clean(skill, 40)))
        c.setFont(font, 11); c.setFillGray(0.15); c.drawString(left + 260, y, _experience(years))
        y -= 7
        c.setStrokeGray(0.9); c.line(left, y, right, y); y -= 15
    y -= 10
    line("My full CV follows on the next pages.", font, 10, 14, 0.35)
    c.showPage(); c.save()
    return buf.getvalue()


def build(job, profile, rows):
    """Write the CV for this job and return its path. Raises when it cannot be made."""
    from pypdf import PdfReader, PdfWriter
    cv = db.abs_path(profile.get("cv_path"))
    if not cv or not os.path.exists(cv):
        raise ValueError("no CV file")
    if not cv.lower().endswith(".pdf"):
        raise ValueError("the CV is not a PDF file")
    reader = PdfReader(cv)
    if reader.is_encrypted and not reader.decrypt(""):
        raise ValueError("the CV file is locked with a password")
    if not len(reader.pages):
        raise ValueError("the CV file has no pages")
    box = reader.pages[0].mediabox
    size = (float(box.width), float(box.height))
    if not (300 <= size[0] <= 1300 and 400 <= size[1] <= 1800):
        size = (595.28, 841.89)   # A4
    writer = PdfWriter()
    writer.add_page(PdfReader(io.BytesIO(_cover_page(size, profile, job, rows))).pages[0])
    for page in reader.pages:
        writer.add_page(page)
    # the file name the employer sees: your own file name, with the company (or the job number) added
    stem = os.path.splitext(os.path.basename(cv))[0]
    tag = re.sub(r"\s+", " ", re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", _clean(job.get("company"), 40))).strip(" .") or str(job["id"])
    folder = os.path.join(db.user_dir(), "files", "tailored", str(job["id"]))
    os.makedirs(folder, exist_ok=True)
    for old in os.listdir(folder):               # one CV per job: the one that was made last
        if old.lower().endswith(".pdf"):
            os.remove(os.path.join(folder, old))
    if tag != str(job["id"]):
        tag = f"{tag} ({job['id']})"      # two jobs at one company: two different files
    path = os.path.join(folder, f"{stem} - {tag}.pdf")
    with open(path, "wb") as f:
        writer.write(f)
    return path


def _drop(job_id):
    """This job goes out with the usual CV: a CV made for it on an earlier try is not "the CV of this job" any more."""
    folder = os.path.join(db.user_dir(), "files", "tailored", str(job_id))
    try:
        for name in os.listdir(folder):
            os.remove(os.path.join(folder, name))
        os.rmdir(folder)
    except OSError:
        pass


def made_for(job_id):
    """The CV that was made for this job, or None."""
    folder = os.path.join(db.user_dir(), "files", "tailored", str(job_id))
    try:
        names = sorted(n for n in os.listdir(folder) if n.lower().endswith(".pdf") and not n.startswith(COVER_NAME))
    except OSError:
        return None
    return os.path.join(folder, names[0]) if names else None


def made_ids():
    """The numbers of all jobs a CV was made for."""
    try:
        ids = {int(n) for n in os.listdir(os.path.join(db.user_dir(), "files", "tailored")) if n.isdigit()}
    except OSError:
        return set()
    return {i for i in ids if made_for(i)}


class NotForYou(Exception):
    """This job is not applied to: its company is on your list, or it matches too few of your skills."""


class NeedsReview(NotForYou):
    """Not sure enough to apply by itself: the job goes on the list for your yes or no."""


NO_SPONSOR = (r"(no|not|unable to|cannot|can ?not|won'?t|do(es)? not|don'?t)\b.{0,40}\b(visa )?sponsor|without (visa )?sponsorship|sponsorship is not|"
              r"must (already )?(have|hold|possess) (the |an? )?(existing |valid )?(right|permission|authori[sz]ation) to work|"
              r"(existing|valid) (work permit|right to work) (is )?required|kein(e)? visa[- ]?sponsor|keine visum|"
              r"(gültige|vorhandene) arbeitserlaubnis (ist )?(erforderlich|vorausgesetzt|zwingend)")
MONEY = r"€|eur\b|euro\b|usd\b|\$|£|gbp\b|chf\b"


def reads(run):
    """Does one of the settings need the text of the job's description?"""
    return bool(run.get("tailor_cv") or _int(run.get("min_match_percent")) > 0 or _int(run.get("review_below_percent")) > 0
                or run.get("skip_no_sponsorship") or str(run.get("skip_if_text") or "").strip() or _int(run.get("min_salary_year")) > 0)


def top_salary(text):
    """The highest yearly amount the text names next to a currency (30.000 €, EUR 65k, $120,000), or None."""
    found = []
    for m in re.finditer(r"(?<![\d.,])(\d{2,3})(?:[.,' ](\d{3})|\s?k\b)(?![\d])", text or "", re.I):
        around = text[max(0, m.start() - 14):m.end() + 14]
        if not re.search(MONEY, around, re.I) or re.search(r"per (month|hour|day)|monat|stunde|/\s?(h|hr|mo)\b", text[m.end():m.end() + 25], re.I):
            continue
        v = int(m.group(1)) * 1000 + (int(m.group(2)) if m.group(2) else 0)
        if 15000 <= v <= 600000:
            found.append(v)
    return max(found) if found else None


def _int(v, default=0):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return default


def blocked(company, url, run):
    """The entry of your "companies not to apply to" list that this job belongs to, or ''."""
    names = [n.strip().lower() for n in re.split(r"[,;\n]+", str(run.get("blocked_companies") or "")) if len(n.strip()) >= 2]
    comp = re.sub(r"\s+", " ", str(company or "")).lower()
    labels = set(re.split(r"[.\-]", db.host(url or "")))
    for n in names:
        if comp and re.search(r"(?<![\wäöüß])" + re.escape(n) + r"(?![\wäöüß])", comp):
            return n
        if re.sub(r"[^a-z0-9äöüß]", "", n) in labels:      # acme.jobs.personio.de is Acme
            return n
    return ""


def match(text, skills):
    """(percent, yours, not yours): of the skills the job text names, how many are in your Skills list.
    percent is None when the text names fewer than three known skills - too few to tell."""
    from . import cvparse
    yours = [r[0] for r in matching(text, skills)]
    low = {str(k).strip().lower() for k in (skills or {})}
    others = [name for name, _, _, _ in cvparse.CATALOG if name.lower() not in low and _named(name, text)]
    total = len(yours) + len(others)
    return (round(100 * len(yours) / total) if total >= 3 else None), yours, others


def gate(job, run, skills, text):
    """Raises NotForYou for a company on your list, or - when you set a minimum - for a job that names too few of
    your skills. A link you added yourself is never held back by the match."""
    company, source = job.get("company"), job.get("source")
    try:
        row = db.q("SELECT company, source FROM jobs WHERE id=?", (job["id"],))
        if row:
            company, source = row[0]["company"] or company, row[0]["source"] or source
    except Exception:
        pass
    hit = blocked(company, job.get("url"), run)
    if hit:
        raise NotForYou(f"'{hit}' is on your list of companies not to apply to")
    floor, ask = _int(run.get("min_match_percent")), _int(run.get("review_below_percent"))
    text = str(text or "")
    if not text.strip():
        return
    try:
        said_yes = str(db.q("SELECT note FROM jobs WHERE id=?", (job["id"],))[0]["note"] or "").startswith("approved")
    except Exception:
        said_yes = False
    own = source == "manual" or said_yes    # a link you added, or a job you said yes to, is never held back
    if not own:
        if run.get("skip_no_sponsorship"):
            m = re.search(NO_SPONSOR, text, re.I)
            if m:
                raise NotForYou(f"the job says it gives no visa sponsorship (\"{re.sub(chr(10), ' ', text[max(0, m.start() - 30):m.end() + 30]).strip()[:110]}\")")
        for phrase in [x.strip() for x in re.split(r"[,;\n]+", str(run.get("skip_if_text") or "")) if len(x.strip()) >= 3]:
            if re.search(r"(?<![\wäöüß])" + re.escape(phrase) + r"(?![\wäöüß])", text, re.I):
                raise NotForYou(f"the job's text contains '{phrase}' (your list of words to leave out)")
        least = _int(run.get("min_salary_year"))
        top = top_salary(text) if least > 0 else None
        if top is not None and top < least:
            raise NotForYou(f"the job names a salary up to {top:,} - below the {least:,} you set")
    if floor <= 0 and ask <= 0:
        return
    pct, yours, others = match(text, skills)
    if pct is None:
        return
    try:
        db.set_job(job["id"], score=pct)
    except Exception:
        pass
    if own:
        return
    detail = f"Yours: {', '.join(yours)[:120] or 'none'}. Also named: {', '.join(others)[:160]}"
    if pct < floor:
        raise NotForYou(f"match {pct}% - below the {floor}% you set. {detail}")
    if pct < ask:
        raise NeedsReview(f"match {pct}% - under the {ask}% you want to look at first. {detail}")


COVER_NAME = "Cover Letter - "


def build_cover(job, profile, template):
    """A cover letter for this job from YOUR text: {company}, {position}, {name}, {date} are filled in, nothing else
    is written. Returns its path; raises when something the text asks for is not known."""
    import datetime as dt
    from reportlab.lib.utils import simpleSplit
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen import canvas
    company = _clean(job.get("company"), 80)
    position = "" if str(job.get("source") or "") == "manual" else \
        _clean(re.split(r"\s+[|\u2013\u2014-]\s+(?:Jobs? at|Careers?|Karriere)\b", _clean(job.get("title"), 200))[0].split(" | ")[0], 110)
    name = _clean(f"{profile.get('first_name', '')} {profile.get('last_name', '')}", 80)
    values = {"company": company, "position": position, "name": name, "date": dt.date.today().strftime("%d.%m.%Y")}
    for key, value in values.items():
        if "{" + key + "}" in template and not value:
            raise ValueError(f"the {key} of this job is not known")
    text = template
    for key, value in values.items():
        text = text.replace("{" + key + "}", value)
    if re.search(r"\{[a-z_]+\}", text):
        raise ValueError("the letter has a placeholder the bot does not know: " + re.search(r"\{[a-z_]+\}", text).group(0))
    font = "Helvetica"
    try:
        fonts = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
        if "JB-Regular" not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont("JB-Regular", os.path.join(fonts, "arial.ttf")))
            pdfmetrics.registerFont(TTFont("JB-Bold", os.path.join(fonts, "arialbd.ttf")))
        font = "JB-Regular"
    except Exception:
        text = text.encode("latin-1", "replace").decode("latin-1")
    w, h, left, top, size, lead = 595.28, 841.89, 64, 770, 11, 15.5
    folder = os.path.join(db.user_dir(), "files", "tailored", str(job["id"]))
    os.makedirs(folder, exist_ok=True)
    for old in os.listdir(folder):
        if old.startswith(COVER_NAME):
            os.remove(os.path.join(folder, old))
    tag = re.sub(r"\s+", " ", re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", _clean(company, 40))).strip(" .")
    path = os.path.join(folder, f"{COVER_NAME}{name or 'application'}" + (f" - {tag}" if tag else "") + f" ({job['id']}).pdf")
    c = canvas.Canvas(path, pagesize=(w, h))
    y = top
    c.setFont(font, size)
    for para in text.replace("\r\n", "\n").split("\n"):
        for row in (simpleSplit(para, font, size, w - 2 * left) or [""]):
            if y < 70:
                c.showPage(); c.setFont(font, size); y = top
            c.drawString(left, y, row)
            y -= lead
    c.showPage(); c.save()
    return path


def profile_for(page, job, profile, run, skills, linkedin=False):
    """The profile to fill this job's form with. The same one - or, for what you switched on in the Settings, a copy
    with the CV made for this job ("tailor_cv") and / or the cover letter made for it ("tailor_cover").
    Raises NotForYou for a job you do not want (company on your list, match below your minimum), nothing else."""
    if profile.get("_cv_checked"):
        return profile
    want_cv = bool(run.get("tailor_cv"))
    letter = str(run.get("cover_template") or "").strip() if run.get("tailor_cover") else ""
    floor = _int(run.get("min_match_percent"))
    text = job_text(page, linkedin) if reads(run) else ""
    gate(job, run, skills, text)
    if not want_cv:
        _drop(job["id"])
    if not (want_cv or letter):
        return profile
    profile = dict(profile, _cv_checked=True)    # once per job: a LinkedIn job that goes on to a company site is not done twice
    if want_cv:
        try:
            rows = matching(text, skills)[:MAX_SKILLS]
            if len(rows) < MIN_SKILLS:
                _drop(job["id"])
                why = "no job description was found on the page" if not text.strip() else \
                    f"the job description names fewer than {MIN_SKILLS} skills of your Skills list"
                db.log(f"CV for job #{job['id']}: your usual CV ({why})")
            else:
                path = build(job, profile, rows)
                db.log(f"CV for job #{job['id']}: a first page with {len(rows)} skills the job asks for was added ({', '.join(r[0] for r in rows)[:160]})")
                profile = dict(profile, cv_path=path, _cv_made=True)
        except ImportError:
            _drop(job["id"])
            db.log("CV for this job: the usual one - the PDF tools are missing, run: pip install -r requirements.txt", "warn")
        except Exception as e:
            _drop(job["id"])
            db.log(f"CV for job #{job['id']}: your usual CV (could not make one for this job: {str(e)[:120]})", "warn")
    if letter:
        try:
            path = build_cover(job, profile, letter)
            db.log(f"cover letter for job #{job['id']}: made from your text ({os.path.basename(path)})")
            profile = dict(profile, cover_letter_path=path)
        except Exception as e:
            db.log(f"cover letter for job #{job['id']}: your usual one ({str(e)[:120]})")
    return profile
