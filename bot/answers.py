"""Decide how to answer a form field.

Order: 1) rules built from your profile/skills  2) answer bank (questions you
answered in the dashboard)  3) unknown -> the bot ASKS you (never guesses).
"""
import datetime as dt
import re

from . import cvparse, db

LEVELS = ["none", "a1", "a2", "b1", "b2", "c1", "c2", "native"]
LEVEL_PATTERNS = {
    "none": [r"\bnone\b|keine|gar nicht|no (language )?(skills|knowledge)"],
    "a1": [r"\ba1\b", r"grundkenntnisse|basic|beginner|elementary|anfänger", r"a1.{0,3}a2",
           r"\bnone\b|keine\b|gar nicht|no (language )?(skills|knowledge)", r"darunter|below"],
    "a2": [r"\ba2\b", r"grundkenntnisse|basic|beginner|elementary", r"a1.{0,3}a2", r"darunter|below"],
    "b1": [r"\bb1\b", r"b1.{0,3}b2", r"intermediate|mittel|conversational|gute? |\bgut\b|good"],
    "b2": [r"\bb2\b", r"b1.{0,3}b2", r"upper|intermediate|conversational|gute? |\bgut\b|good"],
    "c1": [r"\bc1\b", r"c1.{0,3}c2", r"fließend|fluent|verhandlungssicher|professional|advanced|proficient"],
    "c2": [r"\bc2\b", r"c1.{0,3}c2", r"fließend|fluent|verhandlungssicher|professional|proficient|advanced"],
    "native": [r"native|muttersprach|bilingual|zweisprachig"],
}
YES = [r"^\s*(yes|ja)\b"]
NO = [r"^\s*(no|nein)\b"]
# a question that is answered with yes or no ("..., are you willing to relocate?", "Haben Sie ...?")
YESNO_Q = (r"(?:^|[.,;:!?]\s*|\b(?:and|und|or|oder)\s+)(?:are|do|does|did|have|has|will|would|can|could|is|were)\s+(?:you|your)\b|"
           r"\b(?:haben|sind|können|würden|benötigen|brauchen|dürfen|besitzen|verfügen|möchten|wären)\s+sie\b|"
           r"\b(?:hast|bist|kannst|würdest|benötigst|brauchst|darfst|besitzt|verfügst|möchtest|wärst)\s+du\b")
# ... unless it also asks for more than yes or no ("if yes, how many?", "please describe")
OPEN_Q = (r"\b(?:what|which|how|why|where|when|who|whom|describe|explain|elaborate|tell us|list|name|specify|provide|share|state|"
          r"wie|was|welche[rsnm]?|warum|wieso|weshalb|wo|wann|wer|beschreib\w*|erläuter\w*|nenn\w*|begründ\w*)\b")


def norm(s):
    return re.sub(r"\s+", " ", (s or "")).strip().lower()


def option_labels(field):
    return [o["label"] if isinstance(o, dict) else str(o) for o in field.get("options") or []]


def is_yesno(labels):
    s = {re.sub(r"[^a-zäöü]", "", l.lower()) for l in labels if l.strip() and not re.match(PLACEHOLDER, l, re.I)}
    return bool(s) and s <= {"yes", "no", "ja", "nein"}


def pick(labels, patterns):
    """Index of the first option matching the earliest pattern, else None."""
    for p in patterns:
        for i, l in enumerate(labels):
            if re.search(p, l.strip(), re.I):
                return i
    return None


def fmt_date(iso, input_type):
    try:
        d = dt.date.fromisoformat(iso)
    except Exception:
        return iso
    return d.isoformat() if input_type == "date" else d.strftime("%d.%m.%Y")


def called(name):
    """The ways a question may write a skill of your list: "Python (Programming Language)" is asked as "Python",
    "Amazon Web Services (AWS)" as "AWS", "React.js" as "React"."""
    low = re.sub(r"\s+", " ", (name or "").lower()).strip()
    out = [low]
    m = re.fullmatch(r"(.+?)\s*\(([^)]+)\)", low)
    if m:
        out.append(m.group(1))
        if re.fullmatch(r"[a-z0-9+#.]{2,6}", m.group(2)):
            out.append(m.group(2))
    out += [o[:-3] for o in list(out) if o.endswith(".js") and len(o) > 5]
    # a word every question contains ("production") is no skill
    return [o for o in out if len(o) > 1 and o not in ("production", "development", "software", "programming language", "experience", "work")] or [low + "\x00"]


def find_skill(ql, skills):
    names = sorted(((way, name) for name in skills for way in called(name)), key=lambda x: len(x[0]), reverse=True)
    for way, name in names:
        if re.search(r"(?<![\w#+.])" + re.escape(way) + r"(?![\w#+])", ql):
            return name
    return None


# other names a question uses for a skill of your Skills list (the list's own name always counts)
SKILL_ALIASES = [
    (r"\bai\b|llm", r"\bllms?\b|large language models?|gen(erative)?[ -]?ai\b|\bai\b|\bki\b|\brag\b|retrieval[- ]augmented|agentic|\bagents?\b|"
                     r"langchain|langgraph|openai|\bgpt\b|prompt engineering|machine learning|\bml\b|künstliche intelligenz|artificial intelligence"),
    (r"^\.net$|^\.net core$|^asp\.net$", r"dotnet|\.net\b|asp\.net"), (r"^c#$", r"c#|csharp|c sharp"),
    (r"^kubernetes$", r"kubernetes|\bk8s\b"), (r"^ci/cd$", r"ci\s*/\s*cd|continuous (integration|delivery|deployment)|pipelines?"),
    (r"^javascript$", r"javascript|\bjs\b"), (r"^typescript$", r"typescript"), (r"^sql server$", r"sql server|mssql|ms sql|t-sql"),
    (r"^rest api$|^web api$", r"rest(ful)?[ -]?apis?|web[ -]?apis?|\bapis?\b"), (r"^docker$", r"docker|containeri[sz]"),
    (r"^azure$", r"azure"), (r"^microservices$", r"micro[- ]?services?"), (r"^git$", r"\bgit\b|github|gitlab"),
    (r"^agile$", r"agile|scrum|kanban"), (r"^angular$", r"angular"), (r"^sql$", r"\bsql\b"), (r"^devops$", r"devops"),
]
NOT_OWN_WORK = (r"\b(led|lead|leading|manag\w+|supervis\w+|mentor\w*|hired?|recruit\w*|sold|selling|sales|teach\w*|taught|train(ed|ing) (others|teams?|staff))\b|"
                r"geführt|geleitet|leitung|certif|zertifi|degree|abschluss|studi(ed|um)")


def named_skills(ql, skills):
    """Which skills of your Skills list the question names, by their own name or another usual one: {name: years}."""
    out = {}
    for name, years in (skills or {}).items():
        low = name.lower()
        rx = [r"(?<![\w#+.])" + re.escape(way) + r"(?![\w#+])" for way in called(name)] + [alias for mine, alias in SKILL_ALIASES if re.search(mine, low)]
        if any(re.search(r, ql) for r in rx):
            try:
                out[name] = float(years)
            except (TypeError, ValueError):
                pass
    return out


def skill_yes_no(ql, skills):
    """ "Do you have (N years of) hands-on experience with X?" - True when X is in your Skills list (with enough years when
    a number is asked). None when the question names nothing from your list, has a "not", or is about leading or selling."""
    if not re.search(SKILL_Q + r"|deployed|shipped|shipping|prototyp|developed|entwickelt|hands[- ]on", ql) or not (re.search(YESNO_Q, ql) or ql.rstrip().endswith("?")):
        return None
    if re.search(OPEN_Q, ql) or re.search(NEG, ql) or re.search(NOT_OWN_WORK, ql):
        return None
    have = {n: y for n, y in named_skills(ql, skills).items() if y > 0}
    if not have:
        return None
    m = re.search(r"(\d+)\s*\+?\s*(?:-\s*\d+\s*)?(?:years?|jahre\w*)", ql)
    return max(have.values()) >= int(m.group(1)) if m else True


def years_option(labels, years):
    """Pick a range option like '2-3 years' / 'More than 5 years' for a number of years."""
    hits = []
    for i, l in enumerate(labels):
        t = l.lower().replace("–", "-").replace("—", "-")
        nums = [float(n) for n in re.findall(r"\d+(?:\.\d+)?", t)]
        if re.search(r"no experience|keine|none", t):
            ok = years == 0
        elif re.search(r"less than|weniger als|under|unter|<", t) and nums:
            ok = years < nums[0]
        elif re.search(r"more than|mehr als|über|over|>", t) and nums:
            ok = years > nums[0]
        elif re.search(r"\d\s*\+", t) and nums:
            ok = years >= nums[0]
        elif len(nums) >= 2:
            ok = nums[0] <= years <= nums[1]
        elif len(nums) == 1:
            ok = years == nums[0]
        else:
            continue
        if ok:
            hits.append(i)
    return hits[0] if hits else None


def start_patterns(iso):
    try:
        days = (dt.date.fromisoformat(iso) - dt.date.today()).days
    except Exception:
        return []
    more = r"more than|mehr als"
    if days <= 3:
        return [r"sofort|immediate|ab sofort"]
    if days <= 16:
        return [r"zwei wochen|two weeks|2 w"]
    if days <= 35:
        return [rf"^(?!.*({more})).*(einem monat|one month|1 mon)"]
    if days <= 65:
        return [rf"^(?!.*({more})).*(zwei monat|two month|2 mon)"]
    if days <= 95:
        return [rf"^(?!.*({more})).*(drei monat|three month|3 mon)"]
    return [more]


def _level(level):
    level = (level or "none").lower()
    return level if level in LEVELS else "none"


def language_need(ql):
    """The level a yes/no language question asks for."""
    m = re.search(r"\b([abc][12])\b", ql)
    if m:
        return m.group(1)
    if re.search(r"native|muttersprach|mother tongue|first language|erstsprache", ql):
        return "native"
    if re.search(r"grundkenntnisse|basic", ql):
        return "a1"
    return "b2"  # "fluent", "good", "do you speak X" etc.


LANG_WORDS = {"german": r"\bdeutsch\b|deutschkenntnisse|deutsche[nrs]? sprach\w*|\bgerman\b",
              "english": r"\benglisch\b|englischkenntnisse|englische[nrs]? sprach\w*|\benglish\b"}
LANG_Q = (r"sprach|language|kenntnis|proficien|speak|sprechen|sprichst|fluent|fließend|level|niveau|beherrsch|skills|wie gut|"
          r"how (good|well)")
# not a question about how well you speak it: "willing to learn German", "German-speaking customers", "besides English"
LANG_OTHER = (r"learn|lernen|improv|verbesser|willing|bereit|besides|\baußer\b|\bneben\b|\bother\b|weitere|andere|speaking|sprachig|"
              r"sprechend|course|kurs|certificat|zertifikat|nachweis|\btest\b|prüfung|\bexam")


def language_answer(ql, p, labels, is_choice):
    if not re.search(LANG_Q, ql) or re.search(LANG_OTHER, ql):
        return None
    found = []
    for lang, level in (p.get("languages") or {}).items():
        if re.search(LANG_WORDS.get(lang.lower(), r"\b" + re.escape(lang.lower()) + r"\b"), ql):
            found.append(_level(level))
    if len(found) == 1:
        return language_decision(ql, found[0], labels, is_choice)
    if len(found) > 1 and is_choice and is_yesno(labels):   # "German or English?": any of them, "German and English?": all
        need = language_need(ql)
        ok = [LEVELS.index(level) >= LEVELS.index(need) for level in found]
        if re.search(r"\b(or|oder|either|entweder)\b|/", ql):
            return {"action": "choose", "patterns": YES if any(ok) else NO}
        if re.search(r"\b(and|und|both|sowohl)\b|&", ql):
            return {"action": "choose", "patterns": YES if all(ok) else NO}
    return None


def language_decision(ql, level, labels, is_choice):
    level = _level(level)
    if not is_choice:
        return {"action": "text", "value": level.upper() if len(level) == 2 else level.capitalize()}
    if is_yesno(labels):
        return {"action": "choose", "patterns": YES if LEVELS.index(level) >= LEVELS.index(language_need(ql)) else NO}
    return {"action": "choose", "patterns": LEVEL_PATTERNS[level]}


# a negation or reversal turns a yes into a no ("without sponsorship", "non-EU", "keine Arbeitserlaubnis"):
# the rules below cannot tell, so such a question is asked
NEG = (r"\b(without|ohne|not|nicht|no|kein\w*|never|nie|niemals|unable|cannot|restrict\w*|einschränk\w*|except|außer|lack\w*|"
       r"exempt\w*|independent\w*|unabhängig\w*|outside|außerhalb|other than)\b|n't\b|\bnon[- ]")
# a question about what you can do or have done - never answered from the yes/no rules
SKILL_Q = (r"experien|erfahrung|worked|gearbeitet|\bused?\b|\busing\b|built|implemented|certified|zertifi|familiar|vertraut|"
           r"kenntnisse|\bskills?\b|background|knowledge|proficien")
PLACEHOLDER = r"\s*(select|choose|please|bitte|wähl|auswählen|-{2,}|—)"
# more ways a form asks for the consent every application needs (your data is processed for this application)
CONSENT_MORE = (r"gdpr|dsgvo|process(ing)? (of )?(your|my) personal (information|data)|personenbezogene[nr]? daten|"
                r"(allow|permit) us to process|"
                r"(meine|my|ihre|your) (angaben|daten|data|information)\b.{0,90}(verarbeitet|gespeichert|erhoben|processed|stored|collected)")
CONSENT_RX = r"datenschutz|privacy|data protection|\bagbs?\b|nutzungsbedingungen|consent to the (collection|processing)|verarbeitung meiner|" + CONSENT_MORE
# "may we keep your data for other jobs / write to you": needs a word of keeping, contacting or agreeing,
# "are you interviewing for other positions?" is another question
KEEP = (r"consider(ed)?|keep\w*|contact\w*|inform(ed|ieren|iert)?|notif\w*|stor(e|ed|ing)|retain\w*|add(ed|ing)?|includ\w*|berücksichtig\w*|aufnehm\w*|"
        r"aufgenommen|speicher\w*|kontaktier\w*|informier\w*|receiv\w*|send\w*|subscri\w*|erhalten|zusend\w*|abonnier\w*|"
        r"consent\w*|agree\w*|einwillig\w*|zustimm\w*|einverstanden|sign(ing)? up|updates?|interested in (hearing|receiving)")
POOL = (r"talent[ -]?pool|bewerberpool|kandidatenpool|"
        rf"^(?=.*\b(?:{KEEP})\b).*(\bother (open |vacant |suitable |future )?(vacanc|position|job|role|opportunit)|andere[nr]? (stellen|position)|"
        r"future (job|position|vacanc|opportunit|role|opening)|zukünftige|weitere[nr]? (stellen|position))")
CONTACT = (r"newsletter|"
           rf"^(?=.*\b(?:{KEEP})\b).*(marketing|whatsapp|\bsms\b|text messages?)|"
           r"(marketing|whatsapp|\bsms\b|text messages?).{0,60}(communications?|messages|e-?mails|updates|zwecke|purposes|einwillig\w*|consent)")
HEARD = (r"(how|where) did you (first )?(hear|find out|learn)(?: \([^)]*\))? (about|of) (us|this|the (job|position|role|vacancy|opening|opportunity|company)|our)|"
         r"how did you (find|discover|come across) (us|this|our)|"
         r"(how|where) did you (first )?hear (about|of)|how did you become aware|aufmerksam geworden|"
         r"wie (haben sie|hast du) von (uns|der|dieser)|wie (sind sie|bist du) auf uns|woher kennen sie uns")
# a field about somebody or something else than you: its name, e-mail, phone, address, place are not yours
_NOW = r"(?:current|present|most recent|latest|last|aktuell\w*|derzeitig\w*|letzt\w*|jetzig\w*)(?: (?:or|/|and|oder|und) (?:current|present|most recent|latest|last|aktuell\w*|derzeitig\w*|letzt\w*))?"
# the whole question is "your current / most recent employer" - nothing else in it (no "why did you leave", no "manager at")
OWN_EMPLOYER = r"(?:what is |who is |name of )?(?:the name of )?(?:your |ihr |dein )?" + _NOW + r" (?:employer|company|arbeitgeber|firma|unternehmen)(?:'s)?(?: name)?"
OWN_TITLE = r"(?:what is )?(?:your |ihr |dein )?" + _NOW + r" (?:job )?(?:title|position|role|jobtitel|berufsbezeichnung)"
OTHERS = (r"refer|referen[cz]|employer|arbeitgeber|compan(y|ies)|firma|unternehmen|manager|recruiter|friend|freund|supervisor|vorgesetz|"
          r"ansprechpartner|contact person|emergency|notfall|colleague|kolleg|employee|mitarbeiter|mother|mutter|father|vater|spouse|"
          r"partner|parents?\b|eltern|school|schule|universit|hochschule|institution")

# what the site adds to a question: "* (required)", "(optional)", "This field is required.", "(Yes/No)"
BRACKET_MARK = r"[(\[]\s*(?:required|erforderlich|optional|pflichtfeld|mandatory|pflicht|pflichtangabe)\s*[)\]]"
END_MARK = (r"(?:[\s*:]+|(?:^|(?<=[\s.?!*]))(?:this|dies\w*) (?:field|question|frage|feld|angabe|ist)\b[^.?!]{0,30}"
            r"\b(?:required|mandatory|pflichtfeld|erforderlich|pflichtangabe)\.?|(?:^|(?<=[\s.?!*]))pflichtfeld\.?)$")


def question(label):
    """The question as the rules read it: lower case, without what the site adds to it."""
    q = norm(label)
    q = re.sub(BRACKET_MARK, " ", q)
    q = re.sub(r"\*\s*required\b(?=\s*($|we are an equal))", " ", q)      # "...?* Required": a mark of the form, no "require" of the question
    q = re.sub(r"[(\[]?\b(?:yes|ja)\s*(?:/|or|oder)\s*(?:no|nein)\b[)\]]?", " ", q)
    while True:
        new = re.sub(END_MARK, "", q)
        if new == q:
            return norm(q)
        q = new


# ---- work experience in general ----
SOFTWARE = (r"\b(in|im|as|als|within|in der|in the)\s+(a |an |the |der |einem |einer )?(software|softwareentwickl\w*|it\b)[\w -]{0,25}?"
            r"(?=\s*(\?|$|do |have |haben |hast |insgesamt|in total))|software ?(development|engineering|entwicklung)")
FILLER = set("""how many much long years year of do does did you your have had has got in total overall altogether professional work
working worked relevant experience experiences the a an at least minimum more than over several are is there please state indicate
enter number been already currently so far to date what whats s with und or oder and
wie viele viel lange jahre jahren jahr berufserfahrung berufserfahrungen arbeitserfahrung erfahrung erfahrungen haben sie hast du
insgesamt mindestens mehr als über verfügen verfügst mehrjährige mehrjähriger mehrjährigen relevante relevanter relevanten einschlägige
einschlägiger bereits schon ihre ihrer deine deiner bringen bringst mit gesammelt konnten sammeln bitte geben an anzahl der an""".split())


def general_experience(ql):
    """Work experience as such, with nothing that narrows it down: no tool, field, role or task before or after
    the word ("Java experience", "Führungserfahrung", "experience leading teams"). Software development
    counts as general - it is what the profile is about."""
    if not re.search(r"experience|erfahrung|worked|gearbeitet", ql):
        return False
    rest = re.sub(SOFTWARE, " ", ql)
    words = re.findall(r"[a-zäöüß#+][a-zäöüß#+.]*(?:-[a-zäöüß#+.]+)*", rest)
    return not [w for w in words if re.search(r"[a-zäöüß]", w) and w.strip(".") not in FILLER]


def enough_years(q, total):
    """Yes/no for "do you have N years / several years of (general) work experience"."""
    # "... of professional experience, post-graduation?": still your years of work
    q = re.sub(r",?\s*\(?(post[- ]graduation|after graduat\w+|since graduat\w+|nach (dem |ihrem |deinem )?(studium|abschluss))\)?", "", q)
    if not general_experience(q) or re.search(r"less than|weniger als|\bunder\b|\bunter\b|\bmax|höchstens|at most", q):
        return None
    total = total or 0
    m = re.search(r"(\d+)\s*(\+)?\s*(?:-\s*\d+\s*)?(?:years?|jahre\w*)", q)
    if m:
        n = int(m.group(1))
        return total > n if re.search(r"more than|mehr als|\bover\b|\büber\s+\d", q) and not m.group(2) else total >= n
    return True if total >= 3 else None   # "several years": clearly yes from 3 on, else you are asked


# ---- where you live: the place the question names, in English or German ----
COUNTRIES = [["germany", "deutschland"], ["austria", "österreich"], ["switzerland", "schweiz"],
             ["netherlands", "the netherlands", "niederlande", "holland"], ["belgium", "belgien"], ["france", "frankreich"],
             ["spain", "spanien"], ["italy", "italien"], ["poland", "polen"], ["portugal"], ["ireland", "irland"],
             ["sweden", "schweden"], ["denmark", "dänemark"], ["norway", "norwegen"], ["finland", "finnland"],
             ["czech republic", "czechia", "tschechien"], ["hungary", "ungarn"], ["romania", "rumänien"], ["greece", "griechenland"],
             ["luxembourg", "luxemburg"], ["turkey", "türkiye", "türkei"], ["ukraine"], ["russia", "russland"],
             ["united kingdom", "uk", "great britain", "england", "großbritannien", "vereinigtes königreich"],
             ["united states", "usa", "us", "u.s.", "u.s.a.", "united states of america", "america", "vereinigte staaten"],
             ["canada", "kanada"], ["australia", "australien"], ["india", "indien"], ["pakistan"], ["bangladesh", "bangladesch"],
             ["china"], ["japan"], ["singapore", "singapur"], ["united arab emirates", "uae", "vereinigte arabische emirate"],
             ["saudi arabia", "saudi-arabien", "ksa", "kingdom of saudi arabia"], ["egypt", "ägypten"], ["south africa", "südafrika"], ["brazil", "brasilien"],
             ["mexico", "mexiko"]]
CITIES = [["munich", "münchen"], ["cologne", "köln"], ["nuremberg", "nürnberg"], ["vienna", "wien"], ["zurich", "zürich"],
          ["geneva", "genf"], ["berlin"], ["hamburg"], ["frankfurt", "frankfurt am main"], ["stuttgart"], ["düsseldorf", "dusseldorf"],
          ["leipzig"], ["dresden"], ["hanover", "hannover"], ["bremen"], ["dortmund"], ["essen"], ["bonn"], ["karlsruhe"],
          ["mannheim"], ["amsterdam"], ["rotterdam"], ["brussels", "brüssel"], ["paris"], ["london"], ["dublin"], ["madrid"],
          ["barcelona"], ["rome", "rom"], ["milan", "mailand"], ["warsaw", "warschau"], ["prague", "prag"], ["lisbon", "lissabon"],
          ["copenhagen", "kopenhagen"], ["stockholm"], ["new york"], ["dubai"], ["lahore"], ["karachi"], ["islamabad"]]


US_STATES = """alabama alaska arizona arkansas california colorado connecticut delaware florida georgia hawaii idaho illinois indiana iowa kansas
kentucky louisiana maine maryland massachusetts michigan minnesota mississippi missouri montana nebraska nevada ohio oklahoma oregon pennsylvania
tennessee texas utah vermont virginia washington wisconsin wyoming""".split() + ["new hampshire", "new jersey", "new mexico", "north carolina", "north dakota",
             "rhode island", "south carolina", "south dakota", "west virginia", "washington dc", "washington d.c.", "nj", "tx", "nyc", "bay area", "dallas",
             "houston", "austin", "chicago", "atlanta", "boston", "seattle", "san francisco", "los angeles", "denver", "phoenix", "charlotte"]


def _names(table, name):
    name = (name or "").strip().lower()
    for row in table:
        if name in row:
            return set(row)
    return {name} if name else set()


def lives_in(q, p):
    """True / False only when the question names one place we know, and the profile says where you live."""
    if re.search(r"outside|außerhalb|other than|ausland|abroad|\beu\b|europ|region|\barea\b|umgebung|nähe|\bnear|within|radius|"
                 r"\bkm\b|miles|commut|pendel", q):
        return None
    m = re.search(r"(?:\blive|\bliving|\bresid\w+|\bbased|\blocated|\blocal|wohnsitz|wohnhaft|\bleben sie|\blebst du|\bwohnen sie|\bwohnst du)\b"
                  r"(?:\s+(?:derzeit|aktuell|currently|presently|momentan|permanently))?\s+(?:in|im|to)\s+(?:the |der |den )?"
                  r"([a-zäöüß. -]+?)\s*(?:[?.,;!]|$|\s(or|oder|and|und)\s)", q)
    if not m:
        return None
    if m.group(2) and not re.search(RELOCATE_RX, q[m.end():]):
        return None   # "in Berlin or Munich": two places
    place = m.group(1).strip()
    for table, mine in ((COUNTRIES, p.get("country")), (CITIES, p.get("city"))):
        if any(place in row for row in table):
            return (place in _names(table, mine)) if (mine or "").strip() else None
    if place in US_STATES:   # a place in the United States: not yours when you live in another country
        home = _names(COUNTRIES, p.get("country"))
        return False if home and "usa" not in home and any(home & set(row) for row in COUNTRIES) else None
    own = {(p.get("country") or "").strip().lower(), (p.get("city") or "").strip().lower()} - {""}
    return True if place in own else None


RELOCATE_RX = r"relocat|umzug|umzieh|umzuziehen"
NEED_YOU = (r"\b(?:do|does|will|would|did)\s+you\b.{0,40}?\b(?:need|require)\b|\bi (?:will |would |do )?(?:need|require)\b|"
            r"\bare you in need of\b|\b(?:benötigen|brauchen)\s+sie\b|\b(?:benötigst|brauchst)\s+du\b|\bich\s+(?:benötige|brauche)\b|"
            r"\byou (?:have to|must|need to) (?:apply|obtain|get)\b|"
            r"\bis\b.{0,60}\b(?:required|necessary|needed)\b.{0,20}\bfor you\b|"
            r"\bist\b.{0,80}\b(?:erforderlich|notwendig|nötig)\b|\b(?:sind sie|bist du) auf\b.{0,50}\bangewiesen\b")
NEED_WORD = r"benötig|brauch|\bneed|\brequir|erforderlich|notwendig|\bnötig|necessary|angewiesen|\bhave to\b|\bmust\b|\bmüssen\b|\bmusst\b"
HAVE_VERB = r"authori[sz]ed|eligible|entitled|allowed|permitted|berechtigt|befugt|\bhave\b(?! to\b)|\bhold\b|besitz|verfüg|\bhaben sie\b|\bhast du\b"
# "the required work permit" asks whether you HAVE it
NEEDED_THING = (r"\b(?:required|necessary|needed|benötigte\w*|erforderliche\w*|notwendige\w*|nötige\w*)\s+"
                r"(?=(?:valid |gültige\w* )?(?:work|arbeits|visa|visum|aufenthalt|permit|authori|document|unterlagen|erlaubnis|genehmigung|papers|right))")

YN_NAMES = ["pool", "sponsor", "permit", "eu", "relocate", "lives", "onsite", "degree", "privacy", "experience"]


# (regex, question -> True / False / None = cannot tell), in the order of YN_NAMES
def _yn_rules(p):
    degree = (p.get("degree") or "").lower()

    def needs_permit(q):
        """True: the question asks whether you NEED one. False: whether you HAVE one. None: not clear."""
        q = re.sub(NEEDED_THING, "", q)
        need, have = bool(re.search(NEED_YOU, q)), bool(re.search(HAVE_VERB, q))
        if need:
            return None if have else True
        return None if re.search(NEED_WORD, q) else False

    def permit(q):
        asks_need = needs_permit(q)
        if asks_need is None:
            return None
        if not asks_need:
            return bool(p.get("work_permit"))
        if p.get("work_permit"):
            return False
        return None if p.get("eu_citizen") else True   # an EU citizen without a permit may not need one

    def sponsor(q):
        if re.search(r"\bhave\b(?! to\b)|\bhold\b|besitz|already|bereits|\bhaben sie\b|\bhast du\b|authori[sz]ed|eligible|berechtigt", q):
            return None   # "do you have the required visa?" is not "do you need sponsorship?"
        q = re.sub(NEEDED_THING, "", q)
        if re.search(NEED_YOU, q) or re.search(r"sponsor\w*\s+(required|needed|necessary|erforderlich|benötigt|notwendig)\s*\??$", q):
            return bool(p.get("needs_sponsorship"))
        return None

    def has_degree(q):
        if re.search(r"phd|ph\.d|doctor|doktor|promov|promotion|\bmba\b|\bdiplom|recogni|anerkannt|enrol|eingeschrieben|immatrikul|"
                     r"pursuing|currently|aktuell|derzeit|studying|studier(st|en sie)|\bfrom\b|\bvon einer\b|\bals\b|ausbildung|"
                     r"im studium|expect|graduat(e|ing) (in|on|by)\b|\bwhen\b|\bwann\b|\bgpa\b|\bgrade\b|abschlussnote|"
                     r"degree of|to (what|some|a) degree|-degree|(?<!hoch)schulabschluss|berufsabschluss|vertragsabschluss|"
                     r"abschlussarbeit|abschlusszeugnis", q):
            return None  # a particular degree, or another fact about it: the profile does not say
        own_master = bool(re.search(r"master|\bm\.?\s?sc\b", degree))
        own_bachelor = bool(re.search(r"bachelor|\bb\.?\s?sc\b", degree))
        master = bool(re.search(r"master|\bm\.?\s?sc\b|postgrad|graduate degree|aufbaustudium", q))
        if master and not re.search(r"degree|abschluss|studium|bachelor|of (science|arts|engineering)|\bm\.?\s?sc\b|postgrad|universit|hochschul", q):
            return None   # "Scrum Master", "master data"
        bachelor = bool(re.search(r"bachelor|\bb\.?\s?sc\b|undergraduate", q))
        if not p.get("has_degree"):
            return False
        if master and bachelor:      # "Bachelor's or Master's degree"
            ok = True if (own_master or own_bachelor) else None
        elif master:
            ok = True if own_master else False if own_bachelor else None
        elif bachelor:
            ok = True if (own_master or own_bachelor) else None
        else:
            ok = True
        if not ok:
            return ok
        plain = re.sub(r"\bof (science|arts|engineering|laws|business administration)\b", "", q)
        m = re.search(r"(?:degree|abschluss|studium|bachelor\w*|master\w*|\b[bm]\.?\s?sc\.?)\s+(?:in|im|der|des|für)\s+(.*)", plain)
        if m:  # "a degree in X": yes only if your degree names X as a whole
            generic = r"related|similar|equivalent|comparable|vergleichbar|verwandt|ähnlich|relevant|other|ander"
            names = [re.sub(r"^(a|an|the|einem|einer|dem|der)\s+", "", n.strip(" ?.!")) for n in re.split(r",|/|\b(?:or|oder)\b", m.group(1))]
            names = [n for n in names if n and not re.search(generic, n)]
            if not names or not any(re.search(r"(?<![a-zäöüß])" + re.escape(n) + r"(?![a-zäöüß])", degree) for n in names):
                return None
        return True

    def relocate(q):
        if re.search(r"relocated|umgezogen|(need|requir|benötig|brauch)\w*.{0,30}(relocat|umzug)|"
                     r"(relocat\w*|umzugs?)\W*(assistance|support|package|allowance|kosten|costs?|unterstützung|bonus|hilfe|beihilfe)|"
                     r"(have you|haben sie|hast du|already|bereits)\b.{0,40}(relocat|umzug|umzieh)", q):
            return None   # "have you relocated?", "do you need relocation assistance?"
        if re.search(r"(willing|open|prepared|ready|able|happy|bereit|offen|would you|würden sie|würdest du|vorstellen|consider\w*|"
                     r"willingness|bereitschaft|möglich|possible).{0,70}(relocat|umzug|umzieh|umzuziehen)|"
                     r"(relocat\w*|umzug\w*|umzieh\w*|umzuziehen)\b.{0,40}\b(möglich|possible|denkbar|an option|in frage)|umzugsbereit", q):
            return bool(p.get("willing_to_relocate"))
        return None

    def onsite(q):
        if re.search(r"interview|gespräch|located|ansässig|currently|already|bereits|prefer|lieber|bevorzug|\bonly\b|\bnur\b|"
                     r"distance|entfernung|\blive\b|\bliving\b|wohn|nähe|\bnear\b|close (to|by)|hybrid (cloud|app|mobile)|"
                     r"experience|erfahrung|how (many|often)|wie (viele|oft)", q):
            return None
        return bool(p.get("onsite_ok"))

    return [
        # "may we keep you in the talent pool / send you marketing": no
        (POOL + "|" + CONTACT, lambda q: False),
        (r"sponsor|visa (support|sponsorship)|(need|require)\w*\s+(a |an |any |employment |work |valid )*(visa|visum)|visum.{0,30}(benötig|brauch)|"
         r"(benötig|brauch)\w*.{0,30}visum", sponsor),
        (r"(work|arbeits)[ -]?(permit|erlaubnis|authori[sz]ation|genehmigung)|authori[sz]ed to work|"
         r"authori[sz]ation to work|legally (authori|entitled|allowed|permitted)|rechtlich befugt|right to work|eligible to work|"
         r"aufenthaltstitel|berechtigt.{0,30}arbeiten", permit),
        (r"eu[- ]?(citizen|bürger|staatsbürger)|citizen of (the )?(eu\b|european)", lambda q: bool(p.get("eu_citizen"))),
        (RELOCATE_RX, relocate),
        (r"wohnsitz|wohnhaft|\b(live|living|reside|residing|based|located) in\b|\blocal to\b|resid(ent|ence) in|\b(leben|wohnen) sie\b|\b(lebst|wohnst) du\b",
         lambda q: lives_in(q, p)),
        # willing to work on-site / hybrid. How far away you live is another question.
        (r"vor ort|on[- ]?site|in[- ]office|(from|at|in|to) (our|the) .{0,30}office|office attendance|in[- ]person|\bbüro|\bhybrid|commut|pendeln|präsenz", onsite),
        (r"bachelor|master|\b[bm]\.?\s?sc\b|degree|hochschulstudium|studium|abschluss|postgrad|undergraduate", has_degree),
        (r"datenschutz|privacy|data protection|\bagbs?\b|\bterms (and|&|of)\b|(agree|accept|akzeptier|zustimm|einverstanden|read|gelesen).{0,60}\bterms\b|"
         r"nutzungsbedingungen|consent to the (collection|processing)|verarbeitung meiner|" + CONSENT_MORE, lambda q: True),
        # "several years of professional experience?", "5+ years of work experience?": from your total years - only
        # for work experience in general, never for one field, tool or role ("... with Kubernetes?", "... in der Pflege?")
        (r"(mehrjährige\w*|several years|\d+\s*\+?\s*(years?|jahre\w*)|relevant\w*).{0,40}(experience|erfahrung)",
         lambda q: enough_years(q, p.get("total_years"))),
    ]


# "... Is that possible for you?": the question is in the sentence before
ANAPHORA = (r"^.{0,20}\b(that|this|das|dies)\b.{0,25}\b(ok|okay|fine|possible|feasible|acceptable|möglich|in ordnung|work for you|passt)\b.{0,15}$|"
            r"^.{0,25}\b(ok|okay|fine|comfortable|einverstanden|agree)\w* (with|mit) (that|this|it)\b.{0,25}$|"
            r"^.{0,25}\bdamit einverstanden\b.{0,10}$")


def adult(ql, p):
    """ "Are you at least 18 years old?": from your date of birth. None when the question is another one or no date is known."""
    if not re.search(r"\b(at least|mindestens|over|über|older than|älter als)\s*18\b|\b18\s*(years?|jahre)\s*(old|of age|alt)|\b18\s*or\s*(older|over)|volljährig", ql):
        return None
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", str(p.get("dob") or ""))
    if not m or re.search(NEG, ql):
        return None
    y, mo, d = (int(x) for x in m.groups())
    now = dt.date.today()
    return now.year - y - ((now.month, now.day) < (mo, d)) >= 18


def range_option(labels, n):
    """The one option whose range of numbers holds n ("Under €70,000", "€70,000 – €75,000", "€100,000+"), else None."""
    def nums(l):
        return [int(re.sub(r"\D", "", x)) * (1000 if re.search(r"\d\s*k\b", x, re.I) else 1) for x in re.findall(r"\d[\d.,' ]*\d\s*k?\b|\d\s*k?\b", l)]
    hits = []
    for i, l in enumerate(labels):
        v, low = nums(l), l.lower()
        if not v or re.match(PLACEHOLDER, l, re.I):
            continue
        if len(v) >= 2:
            ok = min(v[:2]) <= n <= max(v[:2])
        elif re.search(r"under|below|less than|up to|unter|weniger als|bis\b|<", low):
            ok = n <= v[0] if re.search(r"up to|bis\b", low) else n < v[0]
        elif re.search(r"over|above|more than|über|mehr als|ab\b|\+|>", low):
            ok = n >= v[0]
        else:
            ok = n == v[0]
        if ok:
            hits.append(i)
    return hits[0] if len(hits) == 1 else None


def yes_no(ql, p):
    """The profile's answer to a plain yes/no question or consent: True or False. None when it is not clear
    enough - a negation, two questions that get different answers, a question about skills - then the bot asks.
    Only the sentences that ask count: "This role requires a work permit. Do you have one?" is the second one."""
    grown = adult(ql, p)
    if grown is not None:
        return grown
    # "authorized to work in the US without restriction?": who has no permit at all has none of that kind either.
    # "... without sponsorship?" stays a question for you.
    if not p.get("work_permit") and not re.search(r"sponsor|visa|visum", ql) and not p.get("eu_citizen") and ql.count("?") <= 1 and re.search(
            r"\b(are|do|sind|bist)\b.{0,40}\b(authori[sz]ed|eligible|permitted|entitled|right|authori[sz]ation|berechtigt)\b.{0,60}\b(work|arbeiten)\b.{0,80}"
            r"\b(without|ohne)\b.{0,40}\b(restrictions?|limitations?|einschränkung\w*)\b", ql) \
            and not re.search(r"\b(not|need|require|if|or)\b(?! future)", re.sub(r"restrictions? or \w+", "", ql)):
        return False
    rules = _yn_rules(p)
    POOL_I, PRIVACY, EXPERIENCE, RELOCATE, LIVES, ONSITE = (YN_NAMES.index(n) for n in
                                                           ("pool", "privacy", "experience", "relocate", "lives", "onsite"))
    # sentences; after a colon only when a question starts there ("We need to know: are you ...?")
    # (a full stop ends one only after a whole word: not in "M.Sc. degree", "e.g. LinkedIn")
    sents = [s for s in re.split(r"(?<=[;!?])\s+|(?<=[a-zäöüß0-9)\]]{3}\.)\s+|(?<=:)\s+(?=(?:are|do|does|did|have|has|will|would|can|could|is|were|haben|sind|"
                                 r"können|würden|benötigen|brauchen|dürfen|besitzen|verfügen)\s)", ql) if s.strip()]
    asks = [s for s in sents if s.rstrip().endswith("?") or re.search(YESNO_Q, s)]
    # "If you are not located in X, are you willing to relocate?": the question is what follows the condition
    asks = [re.sub(r"^(?:if|falls|wenn|sofern)\b[^,?]*,\s*(?=\S.*\?\s*$)", "", s) for s in asks]
    sents = [s for s in sents if not (s.rstrip().endswith("?") or re.search(YESNO_Q, s))] + asks
    live = asks or sents

    def where(i, among):
        return [s for s in among if re.search(rules[i][0], s)]

    hits = [i for i in range(len(rules)) if where(i, live)]
    if not hits and len(asks) == 1 and re.search(ANAPHORA, asks[0]):
        said = [s for s in sents if s not in asks]
        back = [i for i in (RELOCATE, ONSITE) if where(i, said)]
        if len(back) == 1 and not any(re.search(NEG, s) for s in where(back[0], said)):
            return bool(p.get("willing_to_relocate" if back[0] == RELOCATE else "onsite_ok"))
    if not hits:
        return None
    text = " ".join(live)

    def value(i):
        got = set()
        for s in where(i, live):
            parts = [c for c in re.split(r"(?<=,)\s+|\s+[-–]\s+", s) if re.search(rules[i][0], c)] or [s]
            if any(re.search(NEG, c) for c in parts):   # a "not" in another part of the sentence does not count
                return None
            got.add(rules[i][1](s))
        return got.pop() if len(got) == 1 else None

    facts = [i for i in hits if i not in (POOL_I, PRIVACY)]
    if POOL_I in hits and re.search(POOL + r"|newsletter", text) and not facts:
        return value(POOL_I)   # keeping your data for other jobs, newsletters: declined, whatever else the text says
    if re.search(SKILL_Q, text) and (re.search(YESNO_Q, text) or "?" in text):
        return value(EXPERIENCE) if facts == [EXPERIENCE] else None
    if POOL_I in hits:
        return value(POOL_I) if not facts else None
    if not facts:
        return value(PRIVACY)
    got = {value(i) for i in facts}
    if sorted(facts) == [RELOCATE, LIVES] and None not in got and re.search(
            r"(live|living|resid\w+|based|located|wohn\w+|leben)\b[^?]{0,60}\b(or|oder)\b[^?]{0,40}(relocat|umzug|umzieh|umzuziehen)", text):
        return True in got   # "are you based in X or willing to relocate?": yes if either is true
    return got.pop() if len(got) == 1 else None   # two questions in one: only if both get the same answer


# what an option that is a whole sentence says about your right to work
def permit_option(label):
    t = label.lower()
    if re.search(r"\b(do not|don'?t|does not|not|no|kein\w*|nicht|ohne|without)\b.{0,30}(need|requir|benötig|brauch|restriction|einschränk|sponsor)|"
                 r"uneingeschränkt|unlimited|unrestricted", t):
        return "free"
    if re.search(r"\b(need|require|benötige|brauche)|can'?t work|cannot work|not yet|noch nicht|visa support", t):
        return "need"
    return None


def sentence_option(ql, labels, p):
    """Options that are whole sentences ("I need a work permit", "Yes, I am willing to relocate"): the one that
    says what the profile says, as a decision - or None."""
    def one(found):
        return {"action": "choose", "patterns": ["^" + re.escape(labels[found[0]].strip()) + "$"]} if len(found) == 1 else None

    rules = _yn_rules(p)
    permit_rx, relocate_rx = rules[YN_NAMES.index("permit")][0], rules[YN_NAMES.index("relocate")][0]
    said = [l.lower() for l in labels if l.strip() and not re.match(PLACEHOLDER, l, re.I)]
    if (len(ql) < 40 and not re.search(permit_rx + "|" + relocate_rx, ql) and len(said) == 2
            and all(re.search(r"eligible to work|" + permit_rx, l) for l in said)):
        # the question is only a heading ("Eligibility:") and both options speak of your right to work
        yes = [i for i, l in enumerate(labels) if re.match(r"\s*(yes|ja)\b", l, re.I) and not re.search(r"\b(not|nicht|kein\w*)\b", l, re.I)]
        no = [i for i, l in enumerate(labels) if re.match(r"\s*(no|nein)\b", l, re.I)]
        if len(yes) == 1 and len(no) == 1:
            return one(yes if p.get("work_permit") else no)
    if re.search(permit_rx, ql):
        want = "free" if p.get("work_permit") else "need"   # the fact itself, however the question is worded
        d = one([i for i, l in enumerate(labels) if permit_option(l) == want])
        if d:
            return d
    elif not re.search(relocate_rx, ql):
        return None
    v = yes_no(ql, p)
    if v is None:
        return None
    start = YES[0] if v else NO[0]
    negated = r"\b(not|nicht|kein\w*|never)\b|n't\b"
    return one([i for i, l in enumerate(labels) if re.search(start, l.strip(), re.I) and (not v or not re.search(negated, l, re.I))])


# a question for the day you can start - not "how many hours are you available", "when did you start"
START_Q = (r"start(ing)?[ -]?(dat(e|um)|termin)|eintritts?(datum|termin)|"
           r"(earliest|frühest\w*|nächstmöglich\w*|possible|möglich\w*|desired|gewünscht\w*)\s+(start|eintritt|beginn|entry|joining)|"
           r"available (from|to start|as of)|verfügbar ab|\bab wann\b|when (can|could|would|will|are) you\b.{0,25}(start|join|begin|available)|"
           r"wann (können|könnten|würden|kannst|könntest) (sie|du)\b.{0,40}(anfangen|beginnen|starten|eintreten|einsteigen)|"
           r"^(availability|verfügbarkeit|start|eintritt|available|verfügbar)\s*\??$|date of (availability|joining|entry)|joining date|"
           r"(start|eintritt|beginn)\w* (frühestens|ab)\b")
NOT_START = (r"interview|gespräch|\bcall\b|\b(link|url)\b|calendly|meeting|\bhours?\b|stunden|\bdid\b|current|aktuell|start-?up|"
             r"days? (per|a) week|tage pro woche")
# a place that is not where you live: the job's, the office's, the one you would like
PLACE_OTHER = (r"prefer|bevorzug|wunsch|desired|appl(y|ying|ication)|bewerb|office|büro|\bstelle\b|position|\bjob\b|arbeitsort|"
               r"einsatzort|\bwhy\b|warum|birth|geburt|interview|\bwork\b|\bworking\b|arbeiten|\bcode\b|vorwahl")
CURRENCIES = {"eur": r"\beur\b|€|euro", "usd": r"\busd\b|\$|dollar", "gbp": r"\bgbp\b|£|pounds?\b", "chf": r"\bchf\b|franken|francs?\b",
              "pkr": r"\bpkr\b", "inr": r"\binr\b|₹", "aed": r"\baed\b|dirham", "pln": r"\bpln\b|zloty|złoty", "sek": r"\bsek\b",
              "cad": r"\bcad\b", "aud": r"\baud\b", "sar": r"\bsar\b|riyal"}


def other_currency(ql, p):
    own = (p.get("salary_currency") or "EUR").strip().lower()
    return any(re.search(rx, ql) for cur, rx in CURRENCIES.items() if cur != own)


def _months(text):
    """A notice period as a number of months (0 = at once), or None: '30 days', '4 Wochen zum Monatsende', '3 months', 'sofort'."""
    t = str(text or "").lower()
    if re.search(r"sofort|immediate|at once|keine|\bnone\b|ab sofort|right away", t):
        return 0
    m = re.search(r"(\d+)\s*(day|tag|week|woche|month|monat)", t)
    if not m:
        return None
    n, unit = int(m.group(1)), m.group(2)
    return round(n / 30) if unit in ("day", "tag") else round(n / 4.3) if unit in ("week", "woche") else n


def notice_option(mine, labels):
    """The one option that says the same notice period as your profile. None when no option, or more than one, does."""
    want = _months(mine)
    if want is None:
        return None
    hits = [i for i, l in enumerate(labels) if _months(l) == want]
    return hits[0] if len(hits) == 1 else None


# a question whose answer belongs in the profile: answered once, it is known for every form and every wording
def profile_key(text):
    ql = re.sub(r"\(.*?\)", "", str(text or "").lower()).strip(" ?:*.")
    if not ql or len(ql) > 60:
        return None
    if re.fullmatch(OWN_EMPLOYER, ql):
        return "current_employer"
    if re.search(OTHERS, ql):
        return None
    if re.fullmatch(r"(nationality|nationalität|staatsangehörigkeit|staatsbürgerschaft|citizenship)", ql):
        return "nationality"
    if re.fullmatch(r"(postal code|post ?code|zip( code)?|plz|postleitzahl)", ql):
        return "postal_code"
    if re.fullmatch(r"(street( and house number| address)?|straße( und hausnummer)?|strasse( und hausnummer)?|address( line( 1)?)?|adresse|anschrift|home address|wohnadresse)", ql):
        return "address"
    return None


# "Which position are you applying for?" - the title of the job the bot is applying to
APPLYING_FOR = r"(which|what) (position|job|role|vacancy)\b.{0,30}(apply|applying|interested)|(position|job|role|vacancy) (you are |you're )?applying for|" \
               r"(auf|für) welche (stelle|position)\b|welche (stelle|position)\b.{0,30}bew[ei]rb|stelle,? auf die (du|sie) (dich|sich) bew|" \
               r"(für|in) welche (stelle|position)\b.{0,30}interessier|^(position|job|stelle) applied for$"


def decide(field, profile, skills, linkedin=False):
    """Return a decision dict, or None if the bot does not know (-> ask the user)."""
    p = profile
    kind = field["kind"]
    label = field.get("label") or ""
    ql = question(label)   # without the site's own marks: "(required)" must never decide an answer
    labels = option_labels(field)
    is_choice = kind in ("select", "radio")
    itype = field.get("input_type") or ""

    # ---- files ----
    if kind == "file":
        # by the field's own name first. The heading of a box with several uploads ("CV and cover letter") names
        # them all: it only counts for a field without a name of its own, or the only upload in the box.
        texts = [ql]
        if field.get("own") is not None:
            own = question(field["own"])
            texts = [own, ql] if field.get("heading") else [own]
        for text in texts:
            if re.search(r"lebenslauf|\bcv\b|resume|résumé|curriculum", text):
                return {"action": "file", "which": "cv"}
            if re.search(r"anschreiben|cover|motivation", text):
                return {"action": "file", "which": "cover"}
            if re.search(r"video", text) and not re.search(r"\b(no|not|kein\w*|ohne|without)\b.{0,15}video", text):
                return {"action": "file", "which": "video"}   # your introduction video, if you uploaded one
        return {"action": "skip"}

    # ---- single checkbox ----
    if kind == "checkbox":
        if re.search(r"\bfollow\b|folgen", ql) and linkedin:
            return {"action": "uncheck"}
        v = yes_no(ql, p)
        if v is not None:
            return {"action": "check" if v else "uncheck"}
        bank = db.bank_answer(label)
        if bank is not None:
            return {"action": "check" if re.match(r"(yes|ja|true|1|check)", bank.strip(), re.I) else "uncheck"}
        return None

    # ---- several tick boxes under one question: only what you answered in the dashboard ----
    if kind == "checkgroup":
        bank = db.bank_answer(label)
        if bank is None:
            return None
        return {"action": "choose", "patterns": ["^" + re.escape(bank.strip()) + "$"], "bank": True}

    # ---- languages (before generic yes/no) ----
    d = language_answer(ql, p, labels, is_choice)
    if d:
        return d

    # ---- years of experience ----
    if re.search(r"\byears?\b|jahre|how long|wie lange", ql) and re.search(r"experien|erfahrung|worked|gearbeitet|years? of", ql):
        skill = find_skill(ql, skills)
        years = None
        if skill is not None:
            years = skills[skill]
        elif general_experience(ql):   # nothing narrows it down: no tool, field or role
            years = p.get("total_years")
        if years is not None and not is_choice and re.search(YESNO_Q, ql) and not re.search(OPEN_Q, ql):
            years = None   # "do you have 5 years of experience?" in a text box is a yes/no question
        if years is not None:
            if is_choice:
                i = years_option(labels, float(years))
                if i is not None:
                    return {"action": "choose_index", "index": i}
            else:
                return {"action": "text", "value": str(years)}
        # unknown skill -> fall through to bank / ask

    # ---- a yes/no question with a text box instead of options: the same profile rules, written out ----
    yesno_text = kind in ("text", "textarea") and itype not in ("email", "tel", "date", "number", "url") \
        and bool(re.search(YESNO_Q, ql)) and not re.search(OPEN_Q, ql)
    if yesno_text:
        v = yes_no(ql, p)
        if v is not None:
            german = bool(re.search(r"\b(sie|du|ihre?[nmrs]?|dein\w*)\b", ql))
            return {"action": "text", "value": (("Ja" if german else "Yes") if v else ("Nein" if german else "No"))}

    # ---- "do you have experience with X?": from your Skills list ----
    if kind in ("select", "radio", "text", "textarea") and (yesno_text or is_choice):
        sk = skill_yes_no(ql, skills)
        if sk is not None:
            if is_choice:
                pats = YES if sk else NO
                if len([l for l in labels if re.search(pats[0], l.strip(), re.I)]) == 1:
                    return {"action": "choose", "patterns": pats}
            else:
                german = bool(re.search(r"\b(sie|du|ihre?[nmrs]?|dein\w*)\b", ql))
                return {"action": "text", "value": (("Ja" if german else "Yes") if sk else ("Nein" if german else "No"))}

    # ---- the language you would like to be spoken to in: the one you know best of those offered ----
    if is_choice and re.search(r"(communication|preferred|interview|bevorzugte|kommunikations)\W*(language|sprache)|(language|sprache).{0,25}(prefer|bevorzug)", ql):
        order = ["native", "muttersprache", "c2", "c1", "b2", "b1", "a2", "a1"]
        best = None
        for i, l in enumerate(labels):
            for lang, level in (p.get("languages") or {}).items():
                names = {"english": "english|englisch", "german": "german|deutsch", "french": "french|französisch", "spanish": "spanish|spanisch"}.get(lang.lower(), re.escape(lang.lower()))
                lv = str(level).lower()
                if re.fullmatch(r"\s*(" + names + r")\s*", l.lower()) and lv in order and (best is None or order.index(lv) < best[0]):
                    best = (order.index(lv), i)
        if best:
            return {"action": "choose_index", "index": best[1]}

    # ---- yes/no style rules ----
    if is_choice and is_yesno(labels):
        v = yes_no(ql, p)
        if v is not None:
            return {"action": "choose", "patterns": YES if v else NO}
    elif is_choice:   # options that are whole sentences ("I need a work permit", "Yes, I am willing to relocate")
        real = [i for i, l in enumerate(labels) if l.strip() and not re.match(PLACEHOLDER, l, re.I)]
        if len(real) == 1 and re.search(CONSENT_RX, ql) and yes_no(ql, p) is True and not re.search(NEG, labels[real[0]].lower()):
            return {"action": "choose_index", "index": real[0]}   # a consent with its one way to give it ("I confirm")
        if (len(real) == 1 and field.get("required") and re.search(r"^\s*(i agree|i accept|i confirm|i consent|agree|accept|confirm|ich stimme zu|einverstanden|ich bestätige)\b", labels[real[0]], re.I)
                and re.search(r"\bi (agree|consent|accept|confirm|acknowledge)\b|ich (stimme|bin einverstanden|bestätige|willige)|personal data|personenbezogene", ql)):
            return {"action": "choose_index", "index": real[0]}   # a required box with one option: without it nothing is sent
        d = sentence_option(ql, labels, p)
        if d:
            return d

    # ---- choice fields from profile ----
    if is_choice:
        if re.search(r"e-?mail", ql) and p.get("email") and not re.search(OTHERS, ql):
            return {"action": "choose", "patterns": [re.escape(p["email"])]}
        if re.search(r"notice period|kündigungsfrist", ql):
            i = notice_option(p.get("notice_period"), labels)
            if i is not None:
                return {"action": "choose_index", "index": i}   # "30 days" in your profile IS "4 Wochen" / "1 month" in the list
        if re.search(r"gender|geschlecht|anrede|salutation", ql):
            g = (p.get("gender") or "").lower()
            pats = {"male": [r"^(male|männlich|mr\.?|herr|mann)\b"], "female": [r"^(female|weiblich|ms\.?|mrs\.?|frau)\b"]}.get(g)
            if pats:
                return {"action": "choose", "patterns": pats}
        if re.search(HEARD, ql) or re.match(r"(quelle|source|referral source)\s*\??$", ql):
            h = re.escape(p.get("heard_from") or "LinkedIn")
            return {"action": "choose", "patterns": [rf"^{h}$", h, r"job ?(board|börse|portal)|social"]}
        if re.search(r"start(?!-?up)|anfangen|available|verfügbar|eintritt|beginnen", ql) and not re.search(NOT_START, ql):
            pats = start_patterns(p.get("start_date") or "")
            if pats and pick(labels, pats) is not None:
                return {"action": "choose", "patterns": pats}
        if re.search(r"salary|gehalt|compensation|vergütung", ql) and not other_currency(ql, p) and not re.search(
                r"current|aktuell|derzeit|present|\blast\b|previous|letzte|bisherig|momentan|hour|stunde|daily|\bday\b|tagessatz|\bweek|\bwoche|month|monat", ql):
            try:
                i = range_option(labels, int(re.sub(r"\D", "", str(p.get("salary") or ""))))
            except ValueError:
                i = None
            if i is not None:
                return {"action": "choose_index", "index": i}   # the range your expected yearly salary lies in
        if re.search(r"nationality|nationalität|staatsangehörigkeit|staatsbürgerschaft|citizenship", ql) and not re.search(OTHERS, ql) and not is_yesno(labels):
            return {"action": "choose", "patterns": [re.escape(p.get("nationality") or "~"), re.escape(p.get("country") or "~")]}
        if re.search(r"\bcountry\b|\bland\b", ql) and not re.search(OTHERS + "|" + PLACE_OTHER, ql) and not is_yesno(labels):
            return {"action": "choose", "patterns": ["^" + re.escape(p.get("country") or "~") + "$", re.escape(p.get("country") or "~")]}

    # ---- text fields from profile ----
    if not is_choice and not yesno_text:
        full = f"{p.get('first_name','')} {p.get('last_name','')}".strip()
        loc = f"{p.get('city','')}, {p.get('country','')}".strip(", ")
        t = None
        mine = not re.search(OTHERS, ql)   # "name of your employer", "e-mail of a reference": not your own data
        if re.search(HEARD, ql):
            t = p.get("heard_from")
        elif re.search(r"\b(link|url)\b", ql) and p.get("intro_video_link") and re.search(
                r"(intro\w*|vorstell\w*|about yourself|present\w* yourself|über (sich|dich)).{0,40}video|video.{0,40}(intro\w*|vorstell\w*|about yourself)", ql):
            t = p.get("intro_video_link")
        elif re.search(r"salary|gehalt|compensation|vergütung", ql):
            # the profile holds the salary you EXPECT per year, in one currency
            if not re.search(r"current|aktuell|derzeit|present|\blast\b|previous|letzte|bisherig|momentan|hour|stunde|daily|\bday\b|tagessatz|"
                             r"\bweek|\bwoche", ql) and not other_currency(ql, p):
                try:
                    n = int(re.sub(r"\D", "", str(p.get("salary") or "0")))
                    t = str(round(n / 12)) if re.search(r"month|monat", ql) else str(n)
                except Exception:
                    t = p.get("salary")
        elif re.search(r"notice period|kündigungsfrist", ql):
            t = p.get("notice_period")
        elif re.search(START_Q, ql) and not re.search(NOT_START, ql):
            t = fmt_date(p.get("start_date") or "", itype)
        elif re.fullmatch(OWN_EMPLOYER, ql.strip(" ?:*.")):
            t = p.get("current_employer")   # YOUR current / most recent employer; empty in the profile = the bot asks
        elif re.fullmatch(OWN_TITLE, ql.strip(" ?:*.")):
            t = p.get("current_title")
        elif re.search(APPLYING_FOR, ql):
            t = p.get("_job_title")   # the job this form is for: known, not guessed (empty = the bot asks)
        elif not mine:
            t = None
        elif itype == "email" or re.search(r"e-?mail", ql):
            t = p.get("email")
        elif itype == "tel" or re.search(r"phone|telefon|mobil|handy", ql):
            t = p.get("phone")
        elif re.search(r"linkedin", ql):
            t = p.get("linkedin")
        elif re.search(r"github", ql):
            t = p.get("github")
        elif re.search(r"first and last|full name|vollständiger name|vor- und nachname", ql):
            t = full
        elif re.search(r"first name|vorname|given name", ql):
            t = p.get("first_name")
        elif re.search(r"last name|nachname|surname|family name", ql):
            t = p.get("last_name")
        elif re.search(r"\bname\b", ql) and not re.search(r"user|file|datei|project|projekt|\bjob\b|stelle|bank|account|konto|maiden|birth|"
                                                           r"geburt|position|title|titel|degree|course|skill|tool|product|produkt", ql):
            t = full
        elif re.search(r"geburtsdatum|geburtstag|date of birth|birth ?date|birthday|\bdob\b|geboren am|when were you born|"
                       r"wann .{0,20}geboren", ql):
            t = fmt_date(p.get("dob") or "", itype)   # only the DATE of birth: not the place, name or country
        elif re.search(r"nationality|nationalität|staatsangehörigkeit|staatsbürgerschaft|citizenship", ql):
            t = p.get("nationality")
        elif re.fullmatch(r"(city|town|stadt|ort|wohnort)", ql.strip(" ?:*")):
            t = p.get("city")   # the field wants the town alone
        elif re.search(r"postal|post ?code|zip|\bplz\b|postleitzahl", ql) and not re.search(r"city|stadt|ort", ql):
            t = p.get("postal_code")
        elif re.search(r"postal|post ?code|zip|\bplz\b|postleitzahl", ql):
            t = f"{p.get('postal_code','')} {p.get('city','')}".strip()
        elif re.search(r"hausnummer|haus-?nr|house ?(number|no\b|nr\b)", ql) and not re.search(r"street|straße|strasse", ql):
            m = re.search(r"\b\d+\s?[a-z]?\b", str(p.get("address") or ""), re.I)
            t = m.group(0) if m else None   # the number alone, out of your address
        elif re.search(r"street|straße|strasse|house|anschrift|address line|^(adresse|address|wohnadresse|home address)$", ql.strip(" ?:*.")) \
                and not re.search(r"e-?mail|\bip\b|web|url", ql):
            t = p.get("address")
        elif re.fullmatch(r"(gender|geschlecht|sex)", ql.strip(" ?:*.")):
            t = {"male": "Male", "female": "Female"}.get(str(p.get("gender") or "").lower()) or p.get("gender")
        elif re.search(r"\bcity\b|\btown\b|\bstadt\b|wohnort|\blocation\b|\b(ihr|dein|aktueller|derzeitiger|current|your) standort\b|\bort\b|"
                       r"where are you\w* (currently |presently |now )?(located|based|living)|where do you (currently |presently )?live", ql) \
                and not re.search(PLACE_OTHER, ql):
            t = loc
        elif re.search(r"\bcountry\b|\bland\b", ql) and not re.search(PLACE_OTHER, ql):
            t = p.get("country")
        elif re.search(r"address|adresse|anschrift", ql) and not re.search(r"\bip\b|web|\burl\b", ql):
            t = f"{p.get('address','')}, {p.get('postal_code','')} {p.get('city','')}, {p.get('country','')}"
        elif re.search(r"website|portfolio|homepage", ql) and p.get("website"):
            t = p.get("website")
        if t:
            return {"action": "text", "value": str(t)}

    # ---- answer bank ----
    bank = db.bank_answer(label)
    if bank is not None:
        if is_choice:
            # only the option that IS your answer. "3" must not pick "30 Tage", "Male" must not pick "Female":
            # if no option is exactly your answer, the form's options are shown to you and you choose.
            return {"action": "choose", "patterns": ["^" + re.escape(bank.strip()) + "$"], "bank": True}
        return {"action": "text", "value": bank, "bank": True}
    return None


# ---------- setting "Answer new questions by itself": your own defaults for questions nobody answered yet ----------
# What must be true about YOU is never answered by a default: there a wrong answer is a false statement to an employer.
ASK_ALWAYS = re.compile(
    r"authori[sz]|permit|erlaubnis|aufenthalt|\bvisa\b|visum|sponsor|citizen|staatsangeh|nationalit|green ?card|h-?1b|eligib|"
    r"convict|criminal|vorstraf|felony|offen[cs]e|disab|behinder|veteran|\brace\b|ethnic|gender|geschlecht|pronoun|religi|"
    r"salary|gehalt|compensation|\bctc\b|\bpay\b|verg\u00fctung|notice|k\u00fcndigungsfrist|start date|eintritt|available from|verf\u00fcgbar|"
    r"pass ?wor[dt]|kennwort|drug|background|non-?compete|employee|mitarbeiter|besch\u00e4ftigt|employed|worked (for|at|here)|"
    r"interview|relative|verwandt|agree|consent|einwillig|zustimm|stimme|datenschutz|privacy|terms|\bagb\b|licen[cs]e|certif|zertifi|"
    r"degree|abschluss|bachelor|master|ph\.?d|speak|language|sprach|kenntnisse|\blive\b|located|(?<!-)\bbased|wohn|relocat|umzug|commut|"
    r"on-?site|travel|reise|clearance|age\b|alter\b|birth|geburt", re.I)
YES_OPTION = re.compile(r"^\W*(yes|ja|oui|s[i\u00ed]|true)\W*$", re.I)
NO_OPTION = re.compile(r"^\W*(no|nein|non|false)\W*$", re.I)
ABOUT_WORK = re.compile(r"experience|did you work|angewendet|erfahrung|worked (with|on|in)|hands-on|familiar|proficien|knowledge of|built|deployed|designed|"
                        r"implemented|developed|used\b|gearbeitet|kennst|vertraut|praktisch", re.I)
YEARS_OF = re.compile(r"how many years|years of [\w /&.+#-]{0,40}experience|wie viele jahre|jahre [\w ]{0,30}erfahrung", re.I)


# what a question about experience is NOT about: the words around its subject
ABOUT_FILLER = FILLER | set("""hands-on hands on practical proven strong solid deep direct commercial industry industries technical production environment
environments any of following technologies technology tools tool such like including include e.g for from this that these those
role roles position using used use worked work working building build built developing develop developed design designed designing implementing implemented
implement deployed deploying deploy delivering delivered creating created maintaining writing familiar familiarity proficient proficiency knowledge
skills skill comfortable similar equivalent related based level projects project systems system software solutions solution applications application
data development engineering engineer developer required yes no been ever we our us i my me it its as by be was were will would can could if so
other own product real world real-world end to end end-to-end large scale large-scale select one please answer used least years' year's yrs how's
erfahrung kenntnisse praktische gearbeitet im in der die das von einem einer eines den dem auf für bei ist""".split())
# words that name nothing although they are written with a capital letter
NO_NAME = set("""do does did have has had are is was were can could will would how what which when where who why if in the a an please describe tell
yes no required optional number years year experience hands-on hands i you your we our and or with for of to as on at from this that not
hast haben sind bist kannst können wie wo was welche welcher wann warum ihre ihr sie du der die das ein eine erfahrung jahre jahren""".split())
# a field of work that is covered by skills with other names. Knowing SQL Server for 8 years IS 8 years with databases.
CATEGORIES = [
    (r"(relational |sql )?(databases?|dbms|rdbms|database (development|management|design|systems?))|datenbank(en)?", r"\bsql\b|postgres|mysql|oracle|mongo|mariadb|sqlite|redis"),
    (r"front-?\s?end( (development|technologies|frameworks?))?", r"angular|react|vue|blazor|javascript|typescript|html"),
    (r"back-?\s?end( (development|technologies|frameworks?))?", r"\.net|c#|java\b|node|python|spring|django|\bphp\b"),
    (r"(public )?cloud( (computing|platforms?|services|technologies|infrastructure))?", r"azure|\baws\b|\bgcp\b|google cloud"),
    (r"web( |-)?(development|applications?|apps?)", r"asp\.net|angular|react|vue|javascript|html|blazor"),
]
# fields of work that go by several names: when only a neighbour stands in the CV, the bot cannot tell and asks
NEAR = [r"health|hospital|medical|clinic|patient|pharma", r"financ|bank|fintech|insur|trading|payment|invest|loan|stock", r"government|public sector|ministry|federal",
        r"\bai\b|\bllms?\b|machine learning|\bml\b|data scien|\bgpt|agent", r"\berp\b|\bsap\b|\bcrm\b|accounting|inventory", r"cloud|azure|\baws\b|\bgcp\b",
        r"test|\bqa\b|quality", r"architect", r"education|school|e-?learning|universit", r"retail|e-?commerce|shop|sales"]


def _in(term, text):
    """Does this text name the term as a whole? "Java" is not in "JavaScript"; "API" is in "APIs"."""
    t = re.escape(term.lower().strip())
    return bool(re.search(r"(?<![\w#+])" + t + r"(?:s|es)?(?![\w#+])", text)) or (
        len(term) > 4 and term.lower().endswith("s") and bool(re.search(r"(?<![\w#+])" + re.escape(term.lower()[:-1]) + r"(?![\w#+])", text)))


def _name_of(parts):
    """A name without the question words around it ("Do Kafka" -> "Kafka"), "" when nothing is left."""
    while parts and parts[0].strip(".,-/").lower() in NO_NAME:
        parts.pop(0)
    while parts and parts[-1].strip(".,-/").lower() in NO_NAME:
        parts.pop()
    name = " ".join(parts).strip(".,-/ ")
    return name if len(name) > 1 and name.lower() not in ABOUT_FILLER else ""


def subject(label):
    """What a question about experience is about: (names, words). names: products and technologies (written with a capital
    letter, or known from the catalogue of skills), words: everything else that is no filler."""
    text = re.sub(r"\s+", " ", re.sub(BRACKET_MARK, " ", label or "")).strip()
    text = re.sub(r"\b(e\.g\.|i\.e\.|etc\.?)", " ", text, flags=re.I)
    names = []
    german = bool(re.search(r"\b(hast|haben|sie|du|bringst|deine?[rnm]?|ihre?[rnm]?|wie|welche[rs]?|und|mit|der|die|das)\b", text.lower())) and not re.search(r"\b(the|you|your|with)\b", text.lower())
    # in German every noun has a capital letter: there only what looks like a product counts (SAP, LangChain, .NET)
    caps = re.finditer(r"(?<![\w])[A-Z][\w+#./&-]*(?: (?:[A-Z][\w+#./&-]*|\d+(?:\.\d+)?\b))*", text) if not german else \
        re.finditer(r"(?<![\w])(?:[A-ZÄÖÜ]{2,}\d*|[A-Z][a-z0-9]+[A-Z][\w+#]*)(?![\w])", text)
    for m in caps:
        names += [n for n in [_name_of(m.group(0).split())] if n]
    low = text.lower()
    for known, rx, _, _ in cvparse.SKILL_RX:
        if rx.search(low) and not any(rx.search(n.lower()) for n in names):
            names.append(known)
    rest = low
    for n in names:
        rest = rest.replace(n.lower(), " ")
    words = [w for w in (x.strip(".-/'") for x in re.findall(r"[^\W\d_][\w+#./'-]*", rest)) if len(w) > 1 and w not in ABOUT_FILLER]
    return names, words


VENDORS = set("microsoft google amazon apache oracle ibm adobe open cloud web".split())
SOFT = r"manag|leader|lead\b|consult|strateg|communicat|support|sales|marketing|agile|scrum|business|analy|technolog|planning|research|training|design|architect|industry|product\b"


def evidence(label, skills, cv_text):
    """Do your Skills and your CV say that you have worked with what the question is about?
    True: it is there. False: nothing of it is there. None: part of it, or something close to it - you have to say."""
    have = " ; ".join(" ; ".join(called(n)) for n, y in (skills or {}).items() if str(y) not in ("0", "0.0", "")) + " ; " + re.sub(r"\s+", " ", cv_text or "").lower()
    if len(re.sub(r"\W", "", cv_text or "")) < 300:
        return None   # no readable CV: "it is not in there" would say nothing
    names, words = subject(label)
    low = question(label)
    terms = names or words
    if not terms:
        return None
    there = [t for t in terms if _in(t, have)]
    if len(there) == len(terms):
        gone = [w for w in words if not _in(w, have)] if names else []
        if len(gone) >= 2 and len(gone) * 3 > len(words):
            return None   # "security controls for an LLM application": LLM is in the CV, the rest is not
        # all of it is there. Several loose words that only happen to stand somewhere in the CV are no proof.
        return True if names or len(terms) <= 2 or re.search(r"\b" + r"\W+(?:\w+\W+){0,2}".join(re.escape(t) for t in terms), have) else None
    if there:
        return True if names and re.search(r"\bor\b|\boder\b|any of|such as|\blike\b|e\.g|z\.\s?b|similar", low) else None
    parts = [w for t in names for w in re.findall(r"[^\W\d_][\w+#.]+", t) if w.lower() not in ABOUT_FILLER]
    if any(_in(w, have) for w in parts if len(parts) > len(names) and w.lower() not in VENDORS):
        return None   # "AI Strategy" with AI in the CV
    if any(re.search(rx, " ".join(terms).lower()) and re.search(rx, have) for rx in NEAR):
        return None   # healthcare, and a hospital system in the CV
    # A product or technology you worked with stands in a CV. Project management, leading, consulting and the like often do not:
    # that it is missing there proves nothing.
    if not names or all(re.search(SOFT, n.lower()) for n in names) or re.search(r"manag|leader|sales|\bsell", " ".join(words)):
        return None
    return False


def category_years(label, skills):
    """Years with a whole field of work ("databases", "cloud"), from the skills that belong to it. None: no such field."""
    ql = question(label)
    m = (re.search(r"(?:experience|erfahrung)\w*\s+(?:do you (?:currently )?have |have you (?:got )?|haben sie |hast du )?(?:with|in|using|mit|of|on)\s+([\w /-]+?)\s*[?*.:]*\s*$", ql)
         or re.search(r"(?:years|jahre) (?:of )?([\w /-]+?)[ -](?:experience|erfahrung)", ql))
    what = norm(m.group(1) if m else "")
    for rx, mine in CATEGORIES:
        if what and re.fullmatch(rx, what):
            got = [float(y) for n, y in (skills or {}).items() if re.search(mine, n.lower()) and re.fullmatch(r"\d+(\.\d+)?", str(y))]
            return max(got) if got else None
    return None


# the same fact about you, asked in many wordings: one earlier answer of yours settles them all
TOPICS = [re.compile(r"non-?\s?compet|non-?\s?solicit|wettbewerbsverbot", re.I), re.compile(r"government employee|employee of (the|a) (\w+ )?government|(federal|government|public) (employee|official|service)\b", re.I)]


def same_fact(label, opts, asked):
    """Your own earlier answer about the same fact ("are you bound by a non-compete?"), as an option of this form.
    Only when all your earlier answers agree, and for a question that asks for the fact itself."""
    ql = question(label)
    yes, no = [o for o in opts if YES_OPTION.match(o)], [o for o in opts if NO_OPTION.match(o)]
    if len(yes) != 1 or len(no) != 1 or re.search(r"\b(willing|agree|sign|accept|free (of|from)|without|not (bound|subject))\b|^if\b", ql):
        return None
    for rx in TOPICS:
        if rx.search(ql):
            said = {norm(a) for t, a in asked if rx.search(t) and not re.search(r"\b(willing|agree|sign|accept|free (of|from)|without|not (bound|subject))\b|^\W*if\b", t.lower())}
            if said and said <= {"no", "nein"}:
                return no[0]
            if said and said <= {"yes", "ja"}:
                return yes[0]
    return None


FOLLOW_UP = re.compile(r"^\W*(if|falls|wenn)\s+(yes|so|ja|applicable|you answered (yes|.yes.)|zutreffend|unsure)\b", re.I)
WHY = re.compile(r"\bwhy\b.{0,60}\b(role|position|job|us|company|join\w*|apply\w*|interested|opportunity|team|work (at|for|with|here)|hire you|good fit|right (fit|person))\b|warum .{0,60}(bewirb|stelle|position|uns\b|job)|"
                 r"what (interests|attracts|excites|motivates) you|tell us (a (bit|little) )?about (yourself|you\b)|about yourself|introduce yourself|"
                 r"(good|right|great|strong) fit (for|as|at)|über (sich|dich)", re.I)


def top_skills(skills):
    """Your technologies, the longest known first. Entries that are no technology ("production", "Databases") are left out."""
    known = {n.lower() for n, _, _, _ in cvparse.CATALOG} | {"python", "aws", "react"}
    num = lambda y: float(y) if re.fullmatch(r"\d+(\.\d+)?", str(y)) else 0
    return [re.sub(r"\s*\(programming language\)", "", n, flags=re.I) for n, y in sorted((skills or {}).items(), key=lambda kv: -num(kv[1])) if num(y) > 0 and (set(called(n)) & known)]


def own_words(p, skills):
    """A few true sentences about you, made only from your profile and Skills."""
    title, years = str(p.get("current_title") or "").strip(), p.get("total_years")
    top = top_skills(skills)[:5]
    if not years or not top:
        return None
    a = "an" if title[:1].lower() in "aeiou" and title else "a"
    return (f"I am {a} {title} with" if title else "I have") + f" {years} years of professional experience, mainly with {', '.join(top[:-1])} and {top[-1]}. " \
        "This position matches the work I have been doing, and I would be glad to tell you more about it in a conversation."


def default_answer(label, kind, labels, run, profile=None, skills=None, cv_text="", asked=(), company=""):
    """See _default(): the plain cases. With "auto_unclear" on (it is, unless switched off) what is unclear there is not asked
    but told from profile and CV with the smaller claim: see selfanswer.py."""
    if not (run or {}).get("auto_answer") or not question(label) or NO_QUESTION.match(label or ""):
        return None
    from . import selfanswer
    full, p = (run.get("auto_unclear", True) is not False), profile or {}
    opts = [l.strip() for l in (labels or []) if l.strip() and not re.match(PLACEHOLDER, l, re.I)]
    if full:
        own = selfanswer.facts(label, kind, opts, p, skills, cv_text, asked, company)
        if own is not None:
            return own
    own = _default(label, kind, labels, run, p, skills, cv_text, asked)
    if own is None and full and str(run.get("auto_experience") or "cv").lower() == "cv" and not ASK_ALWAYS.search(WORK_WORDS.sub(" ", question(label))) \
            and (not FOLLOW_UP.search(question(label)) or (kind == "textarea" and re.search(r"how (have|did|do) you", question(label)))):
        own = selfanswer.work(label, kind, opts, p, skills, cv_text, asked)
    return own


# these words are in ASK_ALWAYS for questions about you; in a question about your work they mean something else
WORK_WORDS = re.compile(r"programming languages?|query language|language models?|web-based|cloud-based|based on|llm based|(your|in a|technical) background|privacy tools|sales targets", re.I)


def _default(label, kind, labels, run, profile=None, skills=None, cv_text="", asked=()):
    """The answer to a question nobody answered yet, or None (= ask you). Only with the setting "auto_answer", and never
    for one of ASK_ALWAYS. Where it comes from:
    (1) experience with something: "auto_experience" = "cv" looks into your Skills and your CV - it is there: Yes, nothing
        of it is there: No / 0 years, only something close to it: you are asked. ("Yes" / "No": that answer every time.)
    (2) a fact you told before in other words (non-compete, government employee): the same answer
    (3) years with something unknown to Skills and CV: "auto_years" if you set it
    (4) a written answer: "auto_text", or for "why this job / about yourself" a few sentences from your profile.
    asked: your earlier answers as [(question, answer)]."""
    if not (run or {}).get("auto_answer"):
        return None
    ql = question(label)
    if not ql or len(ql) > 400:
        return None
    opts = [l.strip() for l in (labels or []) if l.strip() and not re.match(PLACEHOLDER, l, re.I)]
    if kind in ("select", "radio"):
        told = same_fact(label, opts, asked)
        if told:
            return told
    if ASK_ALWAYS.search(ql) or FOLLOW_UP.search(ql):
        return None
    mode = str(run.get("auto_experience") or "cv").strip().lower()
    typed = str(run.get("auto_years") or "").strip()
    typed = typed if re.fullmatch(r"\d{1,2}", typed) else None

    def years():
        y = category_years(label, skills)
        if y is None and re.search(r"(years|jahre) (of )?(information technology|it|software|programming|coding) experience|experience .{0,20}\b(in|with) (information technology|it|programming|coding|software( development| engineering)?)\s*\W*$", ql):
            y = (profile or {}).get("total_years") or None   # your profession as such
            y = float(y) if y else None
        if y is not None:
            return f"{y:g}"
        if mode != "cv":
            return typed
        return typed or ("0" if evidence(label, skills, cv_text) is False else None)

    if kind in ("select", "radio"):
        if YEARS_OF.search(ql) or re.search(r"how many years", ql):
            y = years()
            i = years_option(opts, float(y)) if y is not None else None
            return opts[i] if i is not None else None
        yes, no = [o for o in opts if YES_OPTION.match(o)], [o for o in opts if NO_OPTION.match(o)]
        if len(opts) != 2 or len(yes) != 1 or len(no) != 1 or not ABOUT_WORK.search(ql):
            return None   # a list of other answers: which one is yours cannot be known
        if mode in ("yes", "no"):
            return yes[0] if mode == "yes" else no[0]
        if re.search(NEG, ql) or re.search(r"\bif (yes|so|no)\b", ql):
            return None
        seen = evidence(label, skills, cv_text)
        if re.search(r"\bsales\b|\bsell", ql) or seen and (re.search(r"\d+\s*\+?\s*(years?|jahre)", ql) or re.search(NOT_OWN_WORK, ql)):
            return None   # it is in your CV, but for how long, or as whose lead, only you know
        return None if seen is None else yes[0] if seen else no[0]
    if kind == "text" and YEARS_OF.search(ql):
        return years()
    if kind in ("text", "textarea") and not YEARS_OF.search(ql):
        t = str(run.get("auto_text") or "").strip()
        # a real question only: several words (a box called "Search" or "Enter" is none), and nothing that wants a number
        real = len(words_of(ql)) >= 4 and not re.search(r"\d\s*[-\u2013]\s*\d|scale|skala|rate\b|number|anzahl|how (many|much)|wie viele?|percent|prozent|%|\bdate\b|datum|url|link|e-?mail|phone|telefon", ql, re.I)
        if not real:
            return None
        if t:
            return t[:1500]
        return own_words(profile or {}, skills) if WHY.search(ql) else None
    return None


def not_applicable(label, before):
    """ "If yes, which ones?" right after a question that was answered with No: there is nothing to tell."""
    return bool(FOLLOW_UP.search(question(label))) and bool(NO_OPTION.match(before or ""))


# what a page calls a box that is no question to you: it must not be asked, kept or answered from the answer bank
NO_QUESTION = re.compile(r"^\W*(search|suchen?|enter|yes ?/?no|on|off|select|choose|submit|go|ok|input|text|value|field|answer|option|undefined|null|"
                         r"user ?name|benutzername|(re-?enter |repeat |confirm |new )?(pass ?word|passwort|kennwort))\W*$", re.I)


def words_of(text):
    return re.findall(r"[^\W\d_]{2,}", text or "")
