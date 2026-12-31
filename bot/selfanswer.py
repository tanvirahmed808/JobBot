"""Answers a form question from what is known about you - profile, Skills, CV, your earlier answers - instead of asking.
Used by answers.default_answer(), only with the setting "Auto answers" (auto_answer).

facts():  things about you: where you live, permits, the company you apply to, languages, voluntary statements.
work():   what you have done: yes/no, years, levels, lists and written answers, taken from the CV.
Whatever cannot be told is answered with the smaller claim ("No", fewer years) or not at all (None = ask) - never with a
qualification, permit or fact that is nowhere to be found."""
import re

from . import answers as A
from . import cvparse, db

US = r"\b(us|u\.s\.?a?\.?|usa|united states|america)(?!\w)"
# the same fact, asked in many wordings: one earlier answer of yours settles them all. (topic, never when this is in the question)
SAME = [(re.compile(rx, re.I), re.compile(no, re.I)) for rx, no in [
    (r"\bdisabilit|\bdisabled\b|behinderung", r"accommodat|support you|assist"),
    (r"\bveteran", r"spouse|dependent|worked with"),
    (r"\brace\b|ethnic|hispanic or latino", r"\bteam|divers"),
    (r"pronoun", r"$^"),
    (r"convict|criminal (record|offen)|felony|vorstraf", r"check|willing"),
    (r"drug (test|screen)", r"$^"),
    (r"background (and credit )?(check|screen|investigation)|criminal check", r"$^"),
    (r"relatives?\b|family members?|verwandt|related to (any|a|an) ", r"reference"),
    (r"(willing|able|comfortable|ready|bereit).{0,40}(travel|reisen)|(travel|reise)(bereitschaft| requirement)", r"%|percent|how (much|often|many)|passport"),
    (r"\b(security|sc|dv) clearance|sicherheitsüberprüfung", r"willing|able to obtain"),
    (r"essential (job )?(functions|duties)", r"$^"),
    (r"\b(retain|store|keep|aufbewahr\w*|speicher\w*)\b.{0,50}\b(data|cv|resume|details|application|daten)\b", r"$^"),
    (r"know any(one|body)\b.{0,60}\b(works?|employed|working)\b", r"$^"),
    (r"\b(need|require|benötig\w*)\b.{0,80}(sponsor|\bvisa\b|visum|work permit)|sponsorship (required|needed)", r"without|authori[sz]ed|eligible|\bhave (a|the|any|valid)\b|\bhold\b|exempt|\bno\b|\bnot\b|unable"),
    (r"community background|roman catholic", r"$^"),
    (r"future (open )?(roles?|positions?|openings?)", r"sponsor"),
    (r"driver'?s? licen[cs]e|führerschein", r"$^"),
]]
DECLINE = re.compile(r"(decline|prefer not|do not (want|wish)|don'?t (want|wish)|rather not|choose not|not specified|keine angabe|möchte ich nicht)", re.I)
VOLUNTARY = re.compile(r"\bdisabilit|\bveteran|\brace\b|ethnic|hispanic|gender identity|sexual orientation|transgender|behinderung", re.I)
OUR = r"\b(us|our (company|firm|team|organi[sz]ation|group)|this (company|organi[sz]ation|employer)|uns|unserem? (unternehmen|firma|haus))\b"
AT_COMPANY = re.compile(r"\b(ever|previous(ly)?|already|current(ly)?|former(ly)?|past|before|bereits|früher|aktuell|derzeit|jemals|schon)\b.{0,60}"
                        r"\b(work(ed|ing)? (for|at)|employed (by|at|with)|employee (of|at)|beschäftigt|tätig|mitarbeiter)|"
                        r"\b(work(ed)? (for|at)|employed (by|at|with)|beschäftigt|tätig|mitarbeiter\W{0,3}\w{0,3})\b.{0,120}\b(before|previously|in the past|bereits|früher|aktuell)\b", re.I)
KINDS_OF_EMPLOYER = r"start-?\s?up|agency|agentur|consult|fortune|big four|\bbank\b|government|public|enterprise|similar|\bindustry\b|remote"
DOMAINS = [("health", ["health", "healthcare", "hospital", "medical", "clinic", "pharma"], r"health|hospital|medical|medizin|clinic|patient|pharma"),
           ("finance", ["finance", "financial", "fintech", "banking", "investment", "loan", "trading", "budgeting"], r"financ|bank|fintech|insur|trading|payment|invest"),
           ("government", ["government", "ministry"], r"government|public sector|ministry|behörde"),
           ("education", ["education", "schools"], r"education|bildung|school"),
           ("erp", ["ERP", "inventory", "procurement"], r"\berp\b|inventory|procurement|supply chain")]


def _cvs(cv_text):
    return [t for t in re.split(r"\n\x0c\n", cv_text or "") if t.strip()]


def months(cv_text, terms):
    """How long you worked with one of these words, from the dates of the jobs in the CV that name them (0 = not told)."""
    best = 0
    for text in _cvs(cv_text):
        try:
            _, by, exact = cvparse._experience(text, tuple(terms))
        except Exception:
            continue
        if exact:
            best = max([best] + [by.get(t, 0) for t in terms])
    return best


def _domain(ql):
    return next((d for d in DOMAINS if re.search(d[2], ql)), None)


def years_with(label, skills, cv_text):
    """Years with what the question is about: from Skills, else from the dates of the jobs in the CV. None = nothing found."""
    ql = A.question(label)
    y = A.category_years(label, skills)
    if y is not None:
        return y
    names, words = A.subject(label)
    if re.search(r"\b(project |product |people |team )?management\b|projektmanagement|leadership|führung", ql):
        return None     # "Hospital Management System" in the CV is no experience as a manager
    own = {n: v for n, v in A.named_skills(ql, skills).items() if v > 0}
    if own:
        return max(own.values())
    if not names:       # "running cloud web applications": the years of the fields it names, the shorter ones
        got = []
        for rx, mine in A.CATEGORIES:
            if re.search(r"\b(?:" + rx + r")\b", " ".join(words) + " ; " + ql):
                ys = [float(v) for n, v in (skills or {}).items() if re.search(mine, n.lower()) and re.fullmatch(r"\d+(\.\d+)?", str(v))]
                got.append(max(ys) if ys else 0.0)
        if got:
            return min(got)
    terms = [t for t in names + words if A._in(t, (cv_text or "").lower())]
    if names and not any(t in terms for t in names):
        terms = []      # "Snowflake data warehouse": "data" in the CV says nothing about Snowflake
    m = months(cv_text, terms) if terms else 0
    dom = _domain(ql)
    if not m and dom and not names:
        m = months(cv_text, dom[1])
    if not m and names and terms:
        return 1.0      # it is in the CV, but for how long cannot be told: the smallest number that is true
    return float(cvparse._years(m)) if m else None


def _yes_no(opts):
    yes, no = [o for o in opts if re.match(r"^\W*(yes|ja)\b", o, re.I)], [o for o in opts if re.match(r"^\W*(no|nein)\b", o, re.I)]
    return (yes[0], no[0]) if len(yes) == 1 and len(no) == 1 else (None, None)


def _written(ql, value):
    german = bool(re.search(r"\b(sie|du|ihre?[nmrs]?|dein\w*|bist|hast)\b", ql))
    return ("Ja" if german else "Yes") if value else ("Nein" if german else "No")


def _earlier(ql, opts, asked):
    """Your own earlier answer to the same fact, as an option of this form. None when you never told, or told it differently."""
    for rx, no in SAME:
        if not rx.search(ql) or no.search(ql):
            continue
        said = {A.norm(a) for t, a in asked if rx.search(re.split(r"we are an equal|equal[- ]opportunity", t, flags=re.I)[0]) and not no.search(t) and not re.match(r"\W*if\b", t, re.I)}
        yes, nope = _yes_no(opts)
        agree = [o for o in opts if re.match(r"\W*i (agree|consent|accept)\b", o, re.I)]
        if not yes and len(opts) == 2 and len(agree) == 1:
            yes, nope = agree[0], next(o for o in opts if o != agree[0])
        if yes:
            kinds = {bool(re.match(r"(yes|ja|i (agree|consent|accept))\b", s)) for s in said if re.match(r"(yes|ja|no|nein|i (do not |don't )?(agree|consent|accept))\b", s)}
            return (yes if kinds.pop() else nope) if len(kinds) == 1 else None
        hits = set()
        for s in said:
            core = re.sub(r"\(.*?\)", "", s).strip()
            hits |= {o for o in opts if A.norm(o) == s or (len(core) > 3 and A.norm(re.sub(r"\(.*?\)", "", o)) == core)}
        return hits.pop() if len(hits) == 1 else None
    return None


# roughly, for a salary asked in another currency than the one in the profile: units for one euro
PER_EURO = {"eur": 1, "usd": 1.1, "gbp": .86, "chf": .95, "pkr": 310, "inr": 95, "aed": 4.1, "pln": 4.3, "sek": 11.2, "cad": 1.55, "aud": 1.7, "sar": 4.2}
NOW = r"current|aktuell|derzeit|present|\blast\b|previous|letzte|bisherig|momentan"


def _period(ql):
    return "hour" if re.search(r"hour|stunde", ql) else "day" if re.search(r"daily|\bday\b|per diem|tagessatz", ql) else "week" if re.search(r"\bweek|\bwoche", ql) else "month" if re.search(r"month|monat", ql) else "year"


def _currency(text):
    got = [c for c, rx in A.CURRENCIES.items() if re.search(rx, text.lower())]
    got = [c for c in got if c != "usd"] or got      # "CAD $"
    return got[0] if len(got) == 1 else None


def salary(ql, kind, opts, p, asked):
    """The salary you ask for in the currency of the question: what you said in that currency before, else yours converted."""
    if not re.search(r"salary|gehalt|compensation|vergütung|\bpay\b", ql) or re.search(NOW + r"|\b(is|are|comfortable|accept|agree)\b.{0,60}\b(range|budget)\b", ql) or (opts and _yes_no(opts)[0]):
        return None
    if kind not in ("text", "select", "radio") or not re.search(r"expect|minimum|desired|require|target|wunsch|vorstellung|erwart|want", ql):
        return None
    own, cur, per = (p.get("salary_currency") or "EUR").strip().lower(), _currency(ql + " " + " ".join(opts)), _period(ql)
    digits = re.sub(r"\D", "", str(p.get("salary") or ""))
    if not cur or cur == own and per == "year" and not opts or not digits or own not in PER_EURO:
        return None
    said, parts = {}, {"year": 1, "month": 12, "week": 52, "day": 220, "hour": 1760}
    for t, a in asked:
        tl = A.question(t)
        if re.search(r"salary|gehalt|compensation", tl) and not re.search(NOW, tl) and _currency(tl + " " + a) == cur:
            said.setdefault(_period(tl), []).extend(int(re.sub(r"\D", "", x)) for x in re.findall(r"\d[\d.,]*\d", a)[:1])
    said = {k: v for k, v in said.items() if v}
    yearly = min(min(v) * parts[k] for k, v in said.items()) if said else int(digits) / PER_EURO[own] * PER_EURO[cur]
    n = min(said[per]) if per in said else yearly / parts[per]
    n = int(round(n, -2)) if n >= 5000 else int(round(n))
    if kind == "text":
        return str(n)
    i = A.range_option(opts, n)
    if i is None:       # less than all they offer: their lowest range
        low = [(int(re.sub(r"\D", "", x[0])), o) for o in opts for x in [re.findall(r"\d[\d.,]*\d", o)] if x]
        return min(low)[1] if len(low) == len(opts) > 1 and n < min(low)[0] else None
    return opts[i]


def facts(label, kind, opts, p, skills, cv_text, asked, company=""):
    """What is true about you, or None."""
    ql, listed = A.question(label), kind in ("select", "radio")
    yes, no = _yes_no(opts) if listed else (None, None)
    pick = lambda v: (yes if v else no) if yes else _written(ql, v) if kind in ("text", "textarea") and re.search(A.YESNO_Q, ql) and not re.search(A.OPEN_Q, ql) else None
    home = A._names(A.COUNTRIES, p.get("country"))
    abroad = bool(home) and any(home & set(r) for r in A.COUNTRIES)

    # a question with the employer's whole statement behind it ("Race* We are an equal-opportunity employer ... veteran ...")
    head = re.split(r"\bwe are an equal|\bequal[- ]opportunity|\ball applicants\b", ql)[0].strip() or ql
    money = salary(ql, kind, opts, p, asked)
    if money is not None:
        return money
    if kind == "text" and re.fullmatch(r"(what (is|are) )?(your )?(current|present) (annual |yearly |monthly |gross )*(salary|compensation|ctc)", ql.strip(" ?:*.")):
        said = {a for t, a in asked if re.fullmatch(re.escape(ql.strip(" ?:*.").split()[-2]) + r" \w+", " ".join(A.question(t).strip(" ?:*.").split()[-2:])) and _period(A.question(t)) == _period(ql)}
        return said.pop() if len(said) == 1 else None
    if re.search(r"pronoun", ql):
        said = [m.group(1).lower() for t, a in asked if "pronoun" in t.lower() for m in [re.match(r"\W*(he|she|they)\s*/", a, re.I)] if m]
        if len(set(said)) == 1:
            hit = [o for o in opts if re.match(r"\W*" + said[0] + r"\b(?!.*\bthey\b)" if said[0] != "they" else r"\W*they\b", o, re.I)]
            if not listed:
                return {"he": "He/Him/His", "she": "She/Her/Hers", "they": "They/Them/Theirs"}[said[0]] if kind == "text" else None
            if len(hit) == 1:
                return hit[0]
    # no disability: you can do the work, and need no help with the application
    if re.search(r"essential (job )?(functions|duties)|(need|require|benötig).{0,50}(adjustment|accommodation)|(adjustment|accommodation)s?\b.{0,50}\b(need|require)", ql) and not re.search(r"\b(you|i) (do )?not\b.{0,20}(need|require|able)|\bnot (need|require|able)|unable", ql):
        rx = r"adjustment|accommodation" if not re.search(r"essential", ql) else r"essential"
        said = {bool(re.match(r"\W*(yes|ja)\b", a, re.I)) for t, a in asked if re.search(rx, t, re.I) and ("essential" in t.lower()) == ("essential" in ql) and re.match(r"\W*(yes|ja|no|nein)\b", a, re.I)}
        well = {bool(re.match(r"\W*(no|nein)\b", a, re.I)) for t, a in asked if re.search(r"do you have (a |any )?(\w+ )?disabilit|are you disabled", t, re.I)}
        v = said.pop() if len(said) == 1 else ("essential" in ql) if not said and well == {True} else None
        if v is not None:
            return pick(v) or (_written(ql, v) if kind in ("text", "textarea") else None)
    # what kind of visa you have: none
    if p.get("work_permit") is False and not p.get("eu_citizen") and kind in ("text", "textarea") and re.search(r"(what|which|specify).{0,30}(type|kind) of (visa|work permit)", ql) and not re.search(r"\b(need|require)", ql):
        return "I do not have a visa or work permit yet"
    # reading your data is part of applying; you agreed to it before
    if kind == "checkbox" and re.search(r"\b(consent|agree|einwillig\w*|stimme)\b", ql) and re.search(r"\b(stor|process|collect|retain|speicher|verarbeit)", ql) and re.search(r"\bdata\b|responses|daten", ql) \
            and not re.search(r"marketing|newsletter|third part|waiv|arbitrat|sell|text message|sms", ql):
        said = {A.norm(a) for t, a in asked if re.search(r"consent|agree|einwillig|stimme", t, re.I) and re.search(r"\b(stor|process|collect|retain|speicher|verarbeit)", t, re.I) and re.search(r"\bdata\b|daten", t, re.I)}
        if said and all(re.match(r"(yes|ja|i agree|i consent|i accept)", s) for s in said):
            return "yes"
    if listed:
        if len(opts) == 1 and re.fullmatch(r"\W*(terms( (and|&|of) \w+)?|agb|privacy( policy)?|datenschutz\w*)\W*", ql) and re.match(r"\W*(yes|ja|i agree|i accept)\W*$", opts[0], re.I):
            return opts[0]      # the one way to go on
        told = _earlier(head, opts, asked)
        if told:
            return told
        if VOLUNTARY.search(head):     # a statement nobody has to make
            rest = [o for o in opts if DECLINE.search(o)]
            return rest[0] if len(rest) == 1 else None
        if re.search(r"text messages?|\bsms\b|whatsapp", ql) and re.search(r"consent|agree|receive|zustimm", (ql + " " + " ".join(opts)).lower()) and no:
            return no
        # a security clearance is something you would have told
        if re.search(r"\b(hold|have|possess)\b.{0,30}\b(sc|dv|security|secret|ts/sci)\b.{0,12}\bclear(ance|ed)\b", ql) and no and not re.search(r"clearance|sc cleared", (cv_text or "").lower()) \
                and len(cv_text or "") > 300 and not re.search(r"\b(willing|able|eligible|obtain)\b", ql):
            return no
    elif kind in ("text", "textarea") and re.search(A.YESNO_Q, ql) and (not re.search(A.OPEN_Q, ql) or re.match(r"do you know any(one|body)\b", ql)):
        told = _earlier(head, [_written(ql, True), _written(ql, False)], asked)
        if told and (told in ("No", "Nein") or not re.search(r"\bif (yes|so)\b|\bwenn ja\b", ql)):
            return told
    # you say yourself where you found the job: that is no recommendation by somebody who works there
    if p.get("heard_from") and not re.search(r"refer|friend|colleague|empfehl|freund", str(p["heard_from"]), re.I) \
            and re.search(r"(were|was|are|have) you (been )?referred|did (an?|any) .{0,30}employee refer|von .{0,40}empfohlen", ql):
        return pick(False) or ("Nein" if kind == "text" and "empfohlen" in ql else None)
    # the company you apply to: it is not in your CV, so you have not worked there
    if AT_COMPANY.search(ql) and not re.search(KINDS_OF_EMPLOYER, ql) and not re.search(r"\bif\b|\bwenn\b", ql):
        names = A.subject(label)[0] or re.findall(r"\b(?:bei|für|von|at|for|by|of|with|der)\s+(?:der |den |dem |die |the )?([A-ZÄÖÜ][\w&-]+)", label)
        if (names or re.search(OUR, ql)) and not any(A._in(n, (cv_text or "").lower()) for n in names + ([company] if company else [])) and len(cv_text or "") > 300:
            return pick(False)
    # permits and citizenship: only for a country that is not yours, and only from what the profile says
    known = p.get("work_permit") is False and abroad      # an empty profile says nothing
    if known and not p.get("eu_citizen") and pick(False) and not re.search(r"\b(need|require|benötig|brauch)\w*\b", re.sub(r"without (requir\w+|the need for|need\w*)", "without", ql)):
        own = any(re.search(r"(?<!\w)" + re.escape(n) + r"(?!\w)", ql) for n in home | {str(p.get("nationality") or "~").lower()})
        if not own and not re.search(r"\b(not|willing|apply for|obtain|aware)\b", ql):
            if re.search(r"(authori[sz]\w+|eligible|entitled|right|legally|berechtigt).{0,80}\bwork\b.{0,120}without.{0,40}(sponsor|visa|restrict)", ql) \
                    or re.search(r"\b(have|hold|haben|besitz\w*)\b.{0,40}(residence permit|aufenthaltstitel|aufenthaltserlaubnis|green card)", ql) \
                    or (re.search(r"citizen|green card|permanent resident|h-?1b", ql) and re.search(US + "|h-?1b|green card", ql) and not re.search(r"\bor\b.{0,40}(authori|visa|eligible)", ql)):
                return pick(False)
    if known and not p.get("eu_citizen") and pick(False) and re.search(r"\bright to work in\b.{0,40}\bpermanent", ql) and not any(re.search(r"(?<!\w)" + re.escape(n) + r"(?!\w)", ql) for n in home):
        return pick(False)
    if known and listed and len(opts) == 2 and not p.get("eu_citizen") and re.search(r"work eligibility|eligible to (apply|work|live)", ql):
        other = any(re.search(r"(?<!\w)" + re.escape(n) + r"(?!\w)", ql) for r in A.COUNTRIES if not home & set(r) for n in r)
        nay = [o for o in opts if re.search(r"\b(not|no)\b.{0,20}\beligible", o, re.I)]
        if other and len(nay) == 1 and not any(re.search(r"(?<!\w)" + re.escape(n) + r"(?!\w)", ql) for n in home):
            return nay[0]
    if abroad and listed and re.search(r"where (are|do) you (currently )?(based|located|live|reside)|current (location|country)|current_country|aktueller wohnort|wohnsitzland|country of residence", ql):
        for want in (home, {str(p.get("city") or "~").lower()}):
            hit = [o for o in opts if any(re.search(r"(?<!\w)" + re.escape(n) + r"(?!\w)", o.lower()) for n in want)]
            if len(hit) == 1:
                return hit[0]
        hit = [o for o in opts if re.search(r"^\W*(outside|other country|another country|international|anderes land|rest of (the )?world|non-?us)|einem anderen land|outside (of )?the", o, re.I)]
        return hit[0] if len(hit) == 1 else None
    if p.get("willing_to_relocate") and pick(True) and re.search(r"\b(or|oder)\b.{0,40}(willing|open|able|ready|bereit)?.{0,20}(relocat|umzug|umzuziehen)", ql) and re.search(r"based|live|located|wohn", ql) \
            and not re.search(A.NEG, ql):
        return pick(True)
    # languages: one that is not in the profile is not spoken
    m = re.search(r"\b(?:do you speak|are you fluent in|sprechen sie|sprichst du)\s+([a-zäöü]+)\s*\??\s*$", ql)
    if m and p.get("languages") and pick(False):
        known = {"german": "deutsch", "english": "englisch", "french": "französisch", "spanish": "spanisch", "italian": "italienisch"}
        mine = {l.lower() for l in p["languages"]} | {known.get(l.lower(), "") for l in p["languages"]}
        if m.group(1) not in mine:
            return pick(False)
    if kind in ("text", "textarea"):
        bare = ql.strip(" ?:*.")
        area = PROVINCE.get(str(p.get("city") or "").strip().lower()) if "pakistan" in home else None
        if area and re.fullmatch(r"(state|province|region|administrative area|state ?/ ?province|bundesland)( select a (state|province))?", bare):
            return area
        if p.get("github") and not p.get("website") and re.search(r"\bportfolio\b", ql) and re.search(r"link|url", ql) and not re.search(r"password|video|design|behance|dribbble", ql):
            return p["github"]      # your public work
        if p.get("languages") and re.fullmatch(r"(sprachen|languages?|language skills|sprachkenntnisse|which languages do you speak|welche sprachen (sprechen sie|sprichst du))", bare):
            return ", ".join(f"{n.capitalize()} ({l})" for n, l in p["languages"].items())
        if p.get("degree") and re.fullmatch(r"(höchster (bildungs)?abschluss|highest (degree|level of education|education( level)?)( obtained)?|degree|abschluss|education)", bare):
            return p["degree"]
        if str(p.get("phone") or "").startswith("+") and re.fullmatch(r"(country (phone )?code|phone code|ländercode|landesvorwahl|vorwahl|dialling code)", bare):
            code = _dial(p)
            return code
        if re.search(r"daily rate|day rate|tagessatz", ql) and re.sub(r"\D", "", str(p.get("salary") or "")) and not A.other_currency(ql, p):
            return str(round(int(re.sub(r"\D", "", str(p["salary"]))) / 220))      # the yearly salary you ask for, over 220 working days
    if listed:
        if re.search(r"phone (device )?type|telefonart|type of phone", ql):
            return next((o for o in opts if re.match(r"\W*(mobile?|cell|handy)", o, re.I)), None)
        if re.search(r"(country|phone|area) (phone )?code|ländercode|vorwahl", ql) and _dial(p):
            hit = [o for o in opts if re.search(re.escape(_dial(p)) + r"(?!\d)", o)]
            return hit[0] if len(hit) == 1 else None
        if re.search(r"arbeitszeitmodell|employment type|working (time )?model|full.?time or part", ql):
            return next((o for o in opts if re.search(r"vollzeit|full.?time", o, re.I)), None)
        # where you would like to work: you said you would move
        if p.get("willing_to_relocate") and re.search(r"(desired|preferred|bevorzugt\w*|gewünscht\w*|which|welche\w*)\b.{0,40}(location|office|standort|arbeitsort)|standort möchtest", ql) and not re.search(A.NEG, ql):
            return opts[0] if opts else None
        if p.get("onsite_ok") and re.search(r"(how many|wie viele) (days|tage).{0,60}(office|on-?site|büro|vor ort)", ql):
            n = [(max(int(x) for x in re.findall(r"\d", o)), o) for o in opts if re.search(r"\d", o)]
            return max(n)[1] if n else None
        if re.search(A.HEARD, ql):       # the place you say is not in their list
            hit = [o for o in opts if re.search(r"^\W*(other|others|sonstige\w*|andere\w*|internet|online|job ?(board|börse|portal)s?|social media|web(site)?)\b", o, re.I)]
            return hit[0] if hit else None
        if re.search(r"kündigungsfrist|notice period", ql) and re.search(r"^\s*(30 days|1 month|4 weeks|4 wochen|1 monat)", str(p.get("notice_period") or ""), re.I):
            hit = [o for o in opts if re.search(r"\b(4 (wochen|weeks)|30 (tage|days)|(1|one|ein) (monat|month))\b", o, re.I)]
            return hit[0] if len(hit) == 1 else None
        if known and not p.get("eu_citizen") and re.search(r"arbeitserlaubnis|aufenthalt|work (permit|authori[sz]ation)", ql) and pick(True) is None:
            hit = [o for o in opts if re.search(r"\b(keine|no|do not have|don't have|without)\b", o, re.I) and not re.search(r"\bneed\b|sponsor", o, re.I)]
            return hit[0] if len(hit) == 1 else None
        # the application cannot be read without it: your data is processed for this application
        agree = [o for o in opts if re.match(r"\W*(yes, )?i (agree|consent|accept)\b", o, re.I)]
        if len(opts) == 2 and len(agree) == 1 and re.search(r"(personal (information|data)|privacy)", ql) and re.search(r"process|collect", ql) and re.search(r"application", ql):
            return agree[0]
    if pick(False) and re.search(r"(following )?(licen[cs]e or )?certification\s*:", ql):
        name = label.split(":")[-1].strip(" ?*")
        if len(cv_text or "") > 300 and not A._in(name, cv_text.lower()):
            return pick(False)
    if pick(True) and re.search(r"overlap.{0,40}(time|hours|est\b|pst\b|cet\b)|(time ?zone|est\b|pst\b|cet\b).{0,40}overlap", ql) and re.search(r"\b(can|able|willing|comfortable|could)\b", ql):
        return pick(True)
    return None


# the province a city lies in (Pakistan)
PROVINCE = dict([(c, "Punjab") for c in ("lahore", "faisalabad", "rawalpindi", "multan", "gujranwala", "sialkot", "bahawalpur", "sargodha")]
                + [(c, "Sindh") for c in ("karachi", "hyderabad", "sukkur")] + [("peshawar", "Khyber Pakhtunkhwa"), ("quetta", "Balochistan"), ("islamabad", "Islamabad Capital Territory")])
CODES = {"pakistan": "92", "germany": "49", "india": "91", "austria": "43", "switzerland": "41", "netherlands": "31", "united kingdom": "44", "united states": "1",
         "united arab emirates": "971", "saudi arabia": "966", "bangladesh": "880", "poland": "48", "france": "33", "spain": "34", "italy": "39", "turkey": "90", "egypt": "20"}


def _dial(p):
    phone = re.sub(r"[^\d+]", "", str(p.get("phone") or ""))
    return next(("+" + c for c in sorted(CODES.values(), key=len, reverse=True) if phone.startswith("+" + c)), None)


# ---------- what you have done ----------
RATE = re.compile(r"(scale|skala).{0,30}?(\d+)\s*(?:\(\w+\))?\s*(?:-|–|to|bis)\s*(\d+)|(\d+)\s*(?:-|–|to|bis)\s*(\d+)\W{0,3}\s*(?:scale|skala|\()", re.I)


def lines_of(cv_text):
    """The sentences of the CV about your work, whole (a PDF breaks them over several lines)."""
    out = []
    for text in _cvs(cv_text):
        flat = re.sub(r"-\n(?=[a-z])", "-", text)
        for part in re.split(r"\n\s*[•▪●◦·‣\-–\uf0b7?]\s*|\n\s*\n|\n(?=\s*\d{2}/\d{4})|(?<=[a-z0-9%)]\.)\s+(?=[A-Z])", flat):
            s = re.sub(r"\s+", " ", part).strip(" •▪●·-–")
            if 50 <= len(s) <= 330 and not re.search(r"@|https?:|\||\d{2}/\d{4}", s) and re.match(r"[A-Z]", s) and s.endswith("."):
                if s not in out:
                    out.append(s)
    return out


def written(label, p, skills, cv_text, maxlen=900):
    """A written answer made of your profile and the sentences of your CV that fit the question best."""
    names, words = A.subject(label)
    want = {w.lower().rstrip("s") for w in names + words if len(w) > 2}
    ql = A.question(label)
    if re.search(r"\bai\b|\bllms?\b|\bki\b|genai|generative", ql):
        want |= {"ai", "llm", "ai-assisted", "gpt"}
    scored = []
    for i, s in enumerate(lines_of(cv_text)):
        low = s.lower()
        n = sum(1 for w in want if re.search(r"(?<![\w])" + re.escape(w), low))
        if n:
            scored.append((-n, i, s))
    best = [s for _, _, s in sorted(scored)[:3]]
    about = A.own_words(p, skills)
    if best:
        intro = (about or "").split(". ")[0]
        return ((intro + ". " if intro else "") + "From my work: " + " ".join(best))[:maxlen]
    return None


def level_option(ql, opts, years):
    """ "Which best describes your experience with AWS?": the option that fits the years - never the highest claim."""
    none = [o for o in opts if re.search(r"\b(no|not yet|none|never|minimal|kein\w*)\b", o, re.I)]
    if not years:
        return none[-1] if len(none) == 1 else None
    levels = [(r"\b(expert|experte)\b", 8), (r"\b(advanced|proficient|senior|fortgeschritten)\b", 4), (r"\b(intermediate|good|gut)\b", 2), (r"\b(beginner|basic|junior|anfänger|grundkenntnisse)\b", 0)]
    for rx, least in levels:
        if years >= least:
            hit = [o for o in opts if re.search(rx, o, re.I)]
            if len(hit) == 1:
                return hit[0]
    none += [o for o in opts if re.search(r"not in production|\bonly\b", o, re.I)]
    did = [o for o in opts if o not in none and re.search(r"hands-on|built|deployed|practical|praktisch", o, re.I) and not re.search(r"architected|\blead|expert", o, re.I)]
    return did[0] if did else None


def work(label, kind, opts, p, skills, cv_text, asked=()):
    """What you have done, from Skills and CV; the smaller claim when it is not told. None = not a question of this kind."""
    ql, listed = A.question(label), kind in ("select", "radio", "checkgroup")
    low = re.sub(r"\s+", " ", cv_text or "").lower()
    if len(low) < 300:
        return None
    seen = A.evidence(label, skills, cv_text)
    dom = _domain(ql)
    names = A.subject(label)[0]
    if kind == "checkbox":
        # "tick what you know": the label is one skill
        if len(label) < 60 and names and not re.search(r"none|agree|consent|confirm|stimme|robot|above|oben|privacy|terms", ql):
            return "yes" if seen or A.named_skills(ql, skills) else "no" if seen is False else None
        return None
    m = RATE.search(ql)
    if m and kind == "text":
        top = int(m.group(3) or m.group(5))
        y = years_with(label, skills, cv_text)
        return str(max(1, min(top, round(top * (.5 + min(y, 8) / 20))))) if y and top in (5, 10) else None
    asks_years = bool(A.YEARS_OF.search(ql) or re.search(r"how many years|wie viele jahre", ql))
    if asks_years and (listed or kind == "text") and not (listed and _yes_no(opts)[0]):
        y = years_with(label, skills, cv_text)
        if y is None:       # managing, leading: what you said to the same question before
            topic = re.search(r"management|projektmanagement|leadership|führung", ql)
            told = {a for t, a in asked if topic and topic.group(0) in t.lower() and re.search(r"how many years|wie viele jahre", t, re.I) and re.fullmatch(r"\d{1,2}", a)}
            y = float(min(told, key=int)) if told else 0.0
        if kind == "text":
            return f"{int(y)}" if y >= 1 or not y else "1"
        i = A.years_option(opts, y)
        i = A.years_option(opts, float(int(y))) if i is None else i
        return opts[i] if i is not None else None
    if listed:
        yes, no = _yes_no(opts)
        if yes and len(opts) == 2 and A.ABOUT_WORK.search(ql) and not re.search(A.NEG, ql) and not re.search(r"^if\b", ql):
            n = re.search(r"(\d+)\s*\+?\s*(?:-\s*\d+\s*)?(?:years?|jahre)", ql)
            y = years_with(label, skills, cv_text)
            if n:
                return yes if (y or 0) >= int(n.group(1)) else no
            if re.search(r"\bsales\b|\bsell|certif|licen", ql):
                return no
            if seen or (dom and re.search(dom[2], low) and not names):
                return yes      # a hospital system in the CV IS experience in healthcare
            words = A.subject(label)[1]
            if not names and words and sum(A._in(w, low) for w in words) >= .6 * len(words):
                return yes      # "enterprise web applications": the CV is about nothing else
            if re.search(r"\b(ai|ki)[- ](powered |based )?(tools?|assistants?)\b", ql) and re.search(r"ai-assisted|copilot|cursor|claude code|chatgpt", low):
                return yes
            return no
        if not yes and re.search(r"describes?|reflects?|level|niveau|how far|proficiency|rate your", ql) and re.search(r"experience|erfahrung|knowledge|skill|taken|proficien|level", ql):
            return level_option(ql, opts, years_with(label, skills, cv_text))
        return None
    if kind in ("text", "textarea"):
        given = re.search(r"\(([^)]*,[^)]*)\)|:\s*([^?]*,[^?]*)\?", label)
        if re.search(r"^\W*(\*\*optional - )?(which|what|welche)\b.{0,60}(frameworks?|languages?|technolog\w*|tools?|databases?|platforms?)", ql) and re.search(r"worked|used|experience|know|familiar|gearbeitet|erfahrung|kennst", ql) and not re.search(r"\band (how|why|what)\b", ql):
            if given:
                items = [re.sub(r"^(e\.g\.|or|and|such as)\s+|\betc\.?$", "", x.strip(), flags=re.I).strip() for x in re.split(r"[,/]", given.group(1) or given.group(2))]
                have = [x for x in items if x and (A._in(x, low) or A.named_skills(x.lower(), skills))]
                if have:
                    return ", ".join(have)
            return ", ".join(A.top_skills(skills)[:8]) or None
        if kind == "textarea" or re.search(r"describe|explain|tell us|\bwhy\b|what makes|how (do|did|have|would) you|what (is|was|are|have) your|can you|beschreib|erläuter|warum|was hast du", ql):
            if len(A.words_of(ql)) >= 4 and not re.search(r"\b(how (many|much)|url|link|e-?mail|phone|date|number)\b", ql):
                return written(label, p, skills, cv_text) or A.own_words(p, skills)
        if re.search(A.YESNO_Q, ql) and not re.search(A.OPEN_Q, ql) and A.ABOUT_WORK.search(ql):
            return _written(ql, bool(seen or A.named_skills(ql, skills) or (dom and re.search(dom[2], low) and not names)))
    return None
