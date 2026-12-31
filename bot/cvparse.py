"""Read a CV (PDF / DOCX / TXT) and suggest profile, skills, years and search keywords.

No AI service is used: plain text rules. Everything found here is only a SUGGESTION -
the user confirms or corrects it in the dashboard before it is saved.
"""
import datetime as dt
import re
import zipfile

# (skill name, regex aliases, job-search keyword or None, skills it implies)
CATALOG = [
    ("C#", [r"c#", r"c sharp"], "C# Developer", []),
    (".NET", [r"\.net(?: ?\d+)?", r"dotnet"], ".NET Developer", ["C#"]),
    (".NET Core", [r"\.net core", r"asp\.net core"], None, [".NET", "C#"]),
    ("ASP.NET", [r"asp\.net(?: core| mvc ?\d?| web api)?"], "ASP.NET Developer", [".NET", "C#"]),
    ("Blazor", [r"blazor"], "Blazor Developer", [".NET", "C#"]),
    ("Entity Framework", [r"entity framework(?: core)?", r"ef core"], None, [".NET", "C#"]),
    ("WPF", [r"wpf", r"windows presentation foundation"], None, [".NET", "C#"]),
    ("LINQ", [r"linq"], None, ["C#"]),
    ("Web API", [r"web api"], None, []),
    ("REST API", [r"rest(?:ful)? apis?", r"rest"], None, []),
    ("GraphQL", [r"graphql"], None, []),
    ("gRPC", [r"grpc"], None, []),
    ("Microservices", [r"microservices?"], None, []),
    ("Java", [r"java"], "Java Developer", []),
    ("Spring Boot", [r"spring boot", r"spring"], None, ["Java"]),
    ("Kotlin", [r"kotlin"], "Kotlin Developer", []),
    ("Python", [r"python"], "Python Developer", []),
    ("Django", [r"django"], None, ["Python"]),
    ("Flask", [r"flask"], None, ["Python"]),
    ("FastAPI", [r"fastapi"], None, ["Python"]),
    ("JavaScript", [r"javascript", r"js"], None, []),
    ("TypeScript", [r"typescript"], None, ["JavaScript"]),
    ("Angular", [r"angular(?:js)?(?: ?\d+)?"], "Angular Developer", ["TypeScript", "JavaScript"]),
    ("React", [r"react(?:\.?js)?", r"react native"], "React Developer", ["JavaScript"]),
    ("Vue", [r"vue(?:\.?js)?"], "Vue Developer", ["JavaScript"]),
    ("Next.js", [r"next\.?js"], None, ["React", "JavaScript"]),
    ("Node.js", [r"node(?:\.?js)?"], "Node.js Developer", ["JavaScript"]),
    ("HTML", [r"html5?"], None, []),
    ("CSS", [r"css3?", r"sass", r"scss"], None, []),
    ("Bootstrap", [r"bootstrap"], None, []),
    ("jQuery", [r"jquery"], None, ["JavaScript"]),
    ("PHP", [r"php"], "PHP Developer", []),
    ("Laravel", [r"laravel"], None, ["PHP"]),
    ("Ruby", [r"ruby(?: on rails)?", r"rails"], "Ruby Developer", []),
    ("Go", [r"golang", r"go(?=lang| \(programming)"], "Go Developer", []),
    ("Rust", [r"rust"], "Rust Developer", []),
    ("C++", [r"c\+\+"], "C++ Developer", []),
    ("Swift", [r"swift"], "iOS Developer", []),
    ("Flutter", [r"flutter"], "Flutter Developer", []),
    ("Android", [r"android"], "Android Developer", []),
    ("SQL", [r"sql", r"t-sql", r"pl/sql"], None, []),
    ("SQL Server", [r"(?:ms |microsoft )?sql server", r"mssql", r"azure sql"], None, ["SQL"]),
    ("PostgreSQL", [r"postgres(?:ql)?"], None, ["SQL"]),
    ("MySQL", [r"mysql", r"mariadb"], None, ["SQL"]),
    ("Oracle", [r"oracle"], None, ["SQL"]),
    ("MongoDB", [r"mongodb", r"mongo"], None, []),
    ("Redis", [r"redis"], None, []),
    ("Elasticsearch", [r"elastic ?search"], None, []),
    ("Kafka", [r"kafka"], None, []),
    ("RabbitMQ", [r"rabbitmq"], None, []),
    ("Azure", [r"azure", r"microsoft azure"], "Azure Developer", []),
    ("AWS", [r"aws", r"amazon web services"], "AWS Engineer", []),
    ("GCP", [r"gcp", r"google cloud(?: platform)?"], None, []),
    ("Docker", [r"docker"], None, []),
    ("Kubernetes", [r"kubernetes", r"k8s"], None, []),
    ("Terraform", [r"terraform"], None, []),
    ("CI/CD", [r"ci ?/ ?cd", r"jenkins", r"github actions", r"gitlab ci"], None, []),
    ("Azure DevOps", [r"azure devops"], None, []),
    ("DevOps", [r"devops"], "DevOps Engineer", []),
    ("Git", [r"git", r"github", r"gitlab", r"bitbucket"], None, []),
    ("Linux", [r"linux", r"ubuntu"], None, []),
    ("Agile", [r"agile", r"scrum", r"kanban"], None, []),
    ("Jira", [r"jira"], None, []),
    ("Unit Testing", [r"unit test(?:s|ing)?", r"xunit", r"nunit", r"jest", r"junit", r"pytest"], None, []),
    ("Selenium", [r"selenium", r"playwright", r"cypress"], "QA Automation Engineer", []),
    ("Machine Learning", [r"machine learning", r"ml"], "Machine Learning Engineer", []),
    ("AI / LLM", [r"llms?", r"generative ai", r"genai", r"openai", r"gpt(?:-?\d\w*)?(?:-mini)?", r"prompt engineering",
                  r"ai agents?", r"agentic", r"langchain", r"rag"], "AI Engineer", []),
    ("PyTorch", [r"pytorch"], None, ["Python", "Machine Learning"]),
    ("TensorFlow", [r"tensorflow"], None, ["Python", "Machine Learning"]),
    ("Pandas", [r"pandas", r"numpy"], None, ["Python"]),
    ("Data Engineering", [r"data engineering", r"etl", r"airflow", r"spark", r"databricks"], "Data Engineer", []),
    ("Power BI", [r"power ?bi"], "Power BI Developer", []),
    ("Tableau", [r"tableau"], None, []),
    ("Excel", [r"excel"], None, []),
    ("SAP", [r"sap(?: s/4 ?hana| abap| fi| mm| sd)?"], "SAP Consultant", []),
    ("Salesforce", [r"salesforce"], "Salesforce Developer", []),
    ("Figma", [r"figma"], "UI/UX Designer", []),
    ("Project Management", [r"project management", r"pmp", r"prince2"], "Project Manager", []),
    ("Product Management", [r"product management", r"product owner"], "Product Manager", []),
    ("SEO", [r"seo"], None, []),
    ("Digital Marketing", [r"digital marketing", r"google ads", r"performance marketing"], "Marketing Manager", []),
    ("Accounting", [r"accounting", r"buchhaltung", r"bookkeeping"], "Accountant", []),
]
# stacks a user usually does NOT want if they are missing from the CV -> suggested title filter
STACK_WORDS = {"Java": r"\bjava\b", "PHP": r"\bphp\b", "Ruby": r"\bruby\b", "Go": r"golang|\bgo\b", "Python": r"python",
               "C++": r"c\+\+", "Rust": r"\brust\b", "SAP": r"\bsap\b", "Kotlin": r"kotlin", "Swift": r"\bswift\b|\bios\b",
               "Android": r"android", "React": r"\breact", "Angular": r"angular", "Vue": r"\bvue", "Node.js": r"node\.?js",
               "C#": r"c#|\.net\b", "Salesforce": r"salesforce"}

MONTHS = {"jan": 1, "feb": 2, "mar": 3, "mär": 3, "apr": 4, "may": 5, "mai": 5, "jun": 6, "jul": 7, "aug": 8,
          "sep": 9, "oct": 10, "okt": 10, "nov": 11, "dec": 12, "dez": 12}
_MON = r"(?:jan|feb|mar|mär|apr|may|mai|jun|jul|aug|sep|sept|oct|okt|nov|dec|dez)[a-zä]*\.?"
_DATE = rf"(?:\d{{1,2}}\s?[./]\s?(?:19|20)\d{{2}}|{_MON}\s+(?:19|20)\d{{2}}|(?:19|20)\d{{2}})"
_NOW = r"present|today|heute|current|now|aktuell|ongoing|till date|to date|date"
RANGE_RX = re.compile(rf"({_DATE})\s*(?:-|–|—|to|bis|until)\s*({_DATE}|{_NOW})|(?:since|seit)\s+({_DATE})", re.I)
SECTIONS = [("exp", r"(work|professional|employment|relevant)?\s*(experience|history)|berufserfahrung|beruflicher werdegang|career|projects?|projekte"),
            ("edu", r"education|ausbildung|studium|academic|qualifications?|bildung"),
            ("skills", r"(technical |it[- ]|key |core )?skills|kenntnisse|technologies|tech stack|competenc"),
            ("lang", r"languages?( skills)?|language skills|sprachen|sprachkenntnisse"),
            ("other", r"certifications?|zertifi|awards|interests|hobbies|references|summary|profile|profil|about me|contact|kontakt")]
LEVEL_WORDS = [("native", r"native|mother tongue|muttersprach|bilingual"), ("c2", r"\bc2\b"), ("c1", r"\bc1\b|fluent|fließend|verhandlungssicher|proficient"),
               ("b2", r"\bb2\b|upper[- ]intermediate|professional"), ("b1", r"\bb1\b|intermediate|gute? kenntnisse|conversational"),
               ("a2", r"\ba2\b|elementary"), ("a1", r"\ba1\b|basic|beginner|grundkenntnisse")]
LANG_NAMES = {"german": r"german|deutsch", "english": r"english|englisch", "french": r"french|französisch", "spanish": r"spanish|spanisch",
              "arabic": r"arabic|arabisch", "urdu": r"urdu", "hindi": r"hindi", "turkish": r"turkish|türkisch", "italian": r"italian|italienisch",
              "dutch": r"dutch|niederländisch", "portuguese": r"portuguese|portugiesisch", "russian": r"russian|russisch",
              "polish": r"polish|polnisch", "chinese": r"chinese|mandarin|chinesisch", "punjabi": r"punjabi", "bengali": r"bengali"}


def extract_text(path):
    low = path.lower()
    if low.endswith(".pdf"):
        from pdfminer.high_level import extract_text as pdf_text
        return (pdf_text(path) or "") + "\n" + "\n".join(_pdf_links(path))
    if low.endswith(".docx"):
        with zipfile.ZipFile(path) as z:
            xml = z.read("word/document.xml").decode("utf-8", "ignore")
        xml = re.sub(r"</w:p>", "\n", xml)
        return re.sub(r"<[^>]+>", "", xml)
    with open(path, encoding="utf-8", errors="ignore") as f:
        return f.read()


def _pdf_links(path):
    """Links hidden behind words like "LinkedIn" in a PDF."""
    out = []
    try:
        from pdfminer.pdfpage import PDFPage
        from pdfminer.pdftypes import resolve1
        with open(path, "rb") as f:
            for page in PDFPage.get_pages(f):
                for a in resolve1(page.annots) or []:
                    a = resolve1(a) or {}
                    uri = (resolve1(a.get("A")) or {}).get("URI")
                    if uri:
                        out.append(uri.decode("utf-8", "ignore") if isinstance(uri, bytes) else str(uri))
    except Exception:
        pass
    return out


def _clean(text):
    text = text.replace("\ufb01", "fi").replace("\ufb02", "fl").replace("\u00a0", " ")
    return "\n".join(re.sub(r"[ \t]+", " ", l).strip() for l in text.splitlines())


def _ym(s, end=False):
    s = s.strip().lower()
    if re.fullmatch(_NOW, s):
        t = dt.date.today()
        return t.year * 12 + t.month - 1
    m = re.match(r"(\d{1,2})\s?[./]\s?(\d{4})", s)
    if m:
        return int(m.group(2)) * 12 + min(12, max(1, int(m.group(1)))) - 1
    m = re.match(r"([a-zä]{3})[a-zä]*\.?\s+(\d{4})", s)
    if m and m.group(1) in MONTHS:
        return int(m.group(2)) * 12 + MONTHS[m.group(1)] - 1
    m = re.match(r"(\d{4})", s)
    if m:
        return int(m.group(1)) * 12  # a bare year counts from/to January, so "2017 - 2021" is 4 years
    return None


def _alias_rx(aliases):
    return re.compile(r"(?<![\w#+.])(?:" + "|".join(aliases) + r")(?![\w#+])", re.I)


SKILL_RX = [(name, _alias_rx(al), kw, imp) for name, al, kw, imp in CATALOG]


def find_skills(text, extra=()):
    found = set()
    for name, rx, _, imp in SKILL_RX:
        if rx.search(text):
            found.add(name)
            found.update(imp)
    for name in extra:  # skills the user added by hand
        if re.search(r"(?<![\w#+.])" + re.escape(name) + r"(?![\w#+])", text, re.I):
            found.add(name)
    return found


def _sections(lines):
    """line index -> section name, from heading-looking lines."""
    cur, out = None, []
    for l in lines:
        t = re.sub(r"[^a-zäöü /&-]", "", l.lower()).strip()
        if t and len(t) < 40 and len(t.split()) <= 4:
            for name, rx in SECTIONS:
                if re.fullmatch(rx, t):
                    cur = name
                    break
        out.append(cur)
    return out


def _experience(text, extra):
    """Returns (total_months, {skill: months}, exact) - exact is False when dates could not be tied to jobs."""
    lines = text.split("\n")
    sec = _sections(lines)
    offs, pos = [], 0
    for l in lines:
        offs.append(pos)
        pos += len(l) + 1
    ranges = []
    for i, l in enumerate(lines):
        for m in RANGE_RX.finditer(l):
            a = _ym(m.group(1) or m.group(3))
            b = _ym(m.group(2), end=True) if m.group(2) else _ym("present")
            if a is None or b is None or b < a or b - a > 600:
                continue
            ctx = " ".join(lines[max(0, i - 3): i + 3]).lower()
            is_edu = sec[i] == "edu" or (sec[i] is None and re.search(r"universit|bachelor|master|b\.?sc|school|college|diploma|abitur", ctx))
            if sec[i] in ("lang", "other") or is_edu:
                continue
            ranges.append({"line": i, "a": a, "b": b, "end": offs[i] + len(l)})
    if not ranges:
        return 0, {}, False
    total = set()
    for r in ranges:
        total.update(range(r["a"], r["b"] + 1))

    # mode 1: each date line is followed by that job's text
    blocks = []
    for k, r in enumerate(ranges):
        stop = offs[ranges[k + 1]["line"]] if k + 1 < len(ranges) else len(text)
        nxt = next((offs[i] for i in range(r["line"] + 1, len(lines)) if sec[i] != sec[r["line"]] and sec[i] in ("edu", "lang", "other", "skills")), len(text))
        blocks.append(text[offs[r["line"]]: min(stop, nxt)])
    exact = sum(len(b) > 120 for b in blocks) >= max(1, len(blocks) * 0.6)

    # mode 2: two-column CVs - dates sit apart from the job text. Pair them in order with "Tech used:" style entries.
    if not exact:
        ends = [m.end() for m in re.finditer(r"^(?:tech(?:nolog(?:y|ies))?(?: stack)?(?: used)?|tools|stack|environment|umgebung|technologien)\s*:.*(?:\n(?!\n).*){0,2}", text, re.I | re.M)]
        if len(ends) == len(ranges):
            first = next((offs[i] for i in range(len(lines)) if sec[i] == "exp"), 0)  # skip header + skills list
            starts = [min(first, ends[0])] + ends[:-1]
            blocks = [text[s:e] for s, e in zip(starts, ends)]
            exact = True
    months = {}
    if exact:
        for r, b in zip(ranges, blocks):
            for s in find_skills(b, extra):
                months.setdefault(s, set()).update(range(r["a"], r["b"] + 1))
    return len(total), {s: len(m) for s, m in months.items()}, exact


TITLE_WORD = re.compile(r"developer|engineer|entwickler|ingenieur|architect|architekt|manager|consultant|berater|analyst|designer|administrator|"
                        r"\blead\b|leiter|scientist|specialist|spezialist|intern\b|praktikant|werkstudent|assistant|officer|director|programmer|tester|coordinator|head of", re.I)


def history(path):
    """The jobs and studies as the CV tells them, newest first: ([{company, title, start, end}], [{start, end}]). start and end are
    (year, month), end None = until today. A job whose company or title is not clear is left out - and nothing is
    returned at all when the newest one is not clear: a form asks for that one."""
    if path.lower().endswith(".pdf"):
        from pypdf import PdfReader      # keeps "date  title / company" together where other readers tear them apart
        text = "\n".join(p.extract_text() or "" for p in PdfReader(path).pages)
    else:
        text = extract_text(path)
    lines = [re.sub(r"\s+", " ", l).strip() for l in text.split("\n")]
    lines = [l for l in lines if l]
    sec, jobs, studies = _sections(lines), [], []
    ym = lambda n: (n // 12, n % 12 + 1)
    for i, l in enumerate(lines):
        m = RANGE_RX.match(l)
        if not m or not re.search(r"\d{1,2}\s?[./]\s?\d{4}|[a-zä]{3}", m.group(1) or m.group(3) or "", re.I):
            continue        # a bare year does not tell the month
        a, now = _ym(m.group(1) or m.group(3)), not m.group(2) or bool(re.fullmatch(_NOW, m.group(2).lower()))
        b = None if now else _ym(m.group(2), end=True)
        if a is None or (b is None) != now or (b is not None and b < a):
            continue
        when = {"start": ym(a), "end": None if now else ym(b)}
        rest, after = l[m.end():].strip(" |,-–"), lines[i + 1:i + 6]
        if sec[i] == "edu" or re.search(r"\b(bachelor|master|b\.?sc|m\.?sc|bs|universit\w*|diploma|abitur)\b", rest, re.I):
            studies.append(when)
            continue
        if sec[i] in ("lang", "other", "skills"):
            continue
        company = title = None
        if rest and TITLE_WORD.search(rest) and "," not in rest and after:
            title, company = rest, after[0].split(",")[0].strip()       # "07/2026 - today  Developer" / "Company, City"
        else:
            for n in ([rest] if rest else []) + after:
                if n is not rest and (RANGE_RX.match(n) or re.match(r"[•●▪]", n)):
                    break
                t = re.match(r"([^,]{2,70}),\s*([^,(]{3,70})", n)       # "Company, Developer (.NET)"
                if t and TITLE_WORD.search(t.group(2)) and not TITLE_WORD.search(t.group(1)):
                    company, title = re.sub(r"\s*\([^)]*projects?\)", "", t.group(1), flags=re.I).strip(), t.group(2).strip()
                    break
        if company and title and len(company) < 70 and len(title) < 90 and not re.search(r"@|https?:|:", company + title):
            jobs.append(dict(when, company=company, title=title))
        else:
            jobs.append(dict(when, company=None, title=None))
    jobs.sort(key=lambda j: (j["end"] or (9999, 1), j["start"]), reverse=True)
    if not jobs or not jobs[0]["company"]:
        jobs = []
    return [j for j in jobs if j["company"]], sorted(studies, key=lambda s: s["start"], reverse=True)


def _years(months):
    if months >= 12:
        return months // 12          # round DOWN: never overstate
    return 0.5 if months >= 1 else 0


def parse(text, known_skills=()):
    text = _clean(text)
    lines = [l for l in text.split("\n") if l]
    head = "\n".join(lines[:15])
    low = text.lower()
    prof, notes = {}, []

    # ---- contact ----
    m = re.search(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", text)
    if m:
        prof["email"] = m.group(0)
    for m in re.finditer(r"(?<![\d/.])(\+?\d[\d ()-]{8,18}\d)(?![\d/.])", head):
        if len(re.sub(r"\D", "", m.group(1))) >= 9:
            prof["phone"] = re.sub(r"[ ()-]", "", m.group(1))
            break
    m = re.search(r"(?:https?://)?(?:www\.)?linkedin\.com/in/[\w%-]+", text, re.I)
    if m:
        prof["linkedin"] = m.group(0) if m.group(0).startswith("http") else "https://" + m.group(0)
    m = re.search(r"(?:https?://)?(?:www\.)?github\.com/[\w-]+", text, re.I)
    if m:
        prof["github"] = m.group(0) if m.group(0).startswith("http") else "https://" + m.group(0)
    for l in lines[:6]:
        w = l.split()
        if 2 <= len(w) <= 4 and all(re.fullmatch(r"[A-Za-zÀ-ÿ.'-]+", x) for x in w) and not re.search(r"curriculum|lebenslauf|resume|\bcv\b", l, re.I):
            prof["first_name"], prof["last_name"] = " ".join(w[:-1]), w[-1]
            idx = lines.index(l)
            if idx + 1 < len(lines) and "@" not in lines[idx + 1] and not re.search(r"\d{4}", lines[idx + 1]):
                title = lines[idx + 1]
                title = re.split(r"\b(?:specialis|specializ|with |mit |\||–| - )", title)[0].strip(" ,")
                if 3 < len(title) < 70:
                    prof["current_title"] = title
            break
    m = re.search(r"(?:born|geboren|date of birth|geburtsdatum|dob)\D{0,15}(\d{1,2})[./-](\d{1,2})[./-](\d{4})", text, re.I)
    if m:
        try:
            prof["dob"] = dt.date(int(m.group(3)), int(m.group(2)), int(m.group(1))).isoformat()
        except ValueError:
            pass
    m = re.search(r"^([A-Z][A-Za-zÀ-ÿ .-]{2,30}),\s*([A-Z][A-Za-zÀ-ÿ ]{3,30})(?=\s*(?:\||$|·|,))", head, re.M)
    if m:
        prof["city"], prof["country"] = m.group(1).strip(), m.group(2).strip()
    m = re.search(r"notice period\D{0,20}(\d+\s*(?:days?|weeks?|months?))|kündigungsfrist\D{0,20}(\d+\s*(?:tage|wochen|monate?))", text, re.I)
    if m:
        prof["notice_period"] = (m.group(1) or m.group(2)).strip()
    m = re.search(r"(bachelor|master|b\.?sc\.?|m\.?sc\.?|diplom|ph\.?d|mba)[^\n]{0,70}", text, re.I)
    if m:
        prof["has_degree"], prof["degree"] = True, m.group(0).strip(" .,|")

    # ---- languages ----
    langs = {}
    for name, rx in LANG_NAMES.items():
        for m in re.finditer(rf"\b(?:{rx})\b([^|\n;•]{{0,40}})", text, re.I):
            tail = m.group(1)
            if re.search(r"[a-z]{4,}\s+(developer|engineer|platform|based)", tail, re.I):
                continue
            lvl = next((lv for lv, lrx in LEVEL_WORDS if re.search(lrx, tail, re.I)), None)
            if lvl:
                langs[name] = lvl.upper() if len(lvl) == 2 else lvl
                break

    # ---- skills and years ----
    found = find_skills(text, known_skills)
    total_m, per_skill, exact = _experience(text, known_skills)
    total_years = _years(total_m) if total_m else 0
    m = re.search(r"(\d{1,2})\s*\+?\s*(?:years|jahre)[^\n]{0,25}(?:experience|erfahrung)", text, re.I)
    stated = int(m.group(1)) if m else None
    if stated and (not total_years or abs(stated - total_years) <= 2):
        total_years = stated
    if total_years:
        prof["total_years"] = total_years
    skills = {}
    for s in sorted(found):
        if s in per_skill:
            y = _years(per_skill[s])
            skills[s] = min(y, total_years) if total_years else y
        else:
            skills[s] = None  # mentioned in the CV, but years not clear -> user fills it in
    if found and not exact:
        notes.append("Could not match dates to individual jobs in this CV layout, so years per skill are left empty for you to fill in.")
    elif any(v is None for v in skills.values()):
        notes.append("Some skills are only listed in your skills section, without a job next to them. Enter their years yourself.")
    if not text.strip():
        notes.append("No text could be read from this file. If it is a scanned image, upload a text-based PDF or fill in the details by hand.")

    # ---- search keywords and title filter ----
    ranked = sorted(found, key=lambda s: -(skills.get(s) or 0))
    kws = []
    if prof.get("current_title"):
        kws.append(prof["current_title"])
    for s in ranked:
        if (skills.get(s) or 0) < 2 and len(kws) >= 2:
            continue  # only build searches around skills with real experience
        kw = next((k for n, _, k, _ in SKILL_RX if n == s), None)
        if kw and kw not in kws:
            kws.append(kw)
    title_l = (prof.get("current_title") or "").lower()
    miss = {name: rx for name, rx in STACK_WORDS.items() if name not in found and not re.search(rx, title_l)}
    missing = list(miss.values())
    return {"profile": prof, "languages": langs, "skills": skills, "keywords": kws[:6],
            "exclude_title": "|".join(missing), "exclude_names": list(miss), "total_years": total_years, "notes": notes,
            "chars": len(text)}


def parse_file(path, known_skills=()):
    return parse(extract_text(path), known_skills)
