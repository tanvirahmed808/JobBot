"""The profile rules must not be fooled by a loose word: the site's "(required)" mark, a question in another
sense, a field about somebody else. Each case here once got a wrong answer; now it is right or it is asked."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8")
from bot import config, answers
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fixture; fixture.setup()
P, S = config.get("profile"), config.get("skills")
assert not P["work_permit"] and P["needs_sponsorship"] and P["has_degree"] and "bachelor" in P["degree"].lower(), P
assert P["total_years"] == 8 and P["city"] == "Lahore" and P["country"] == "Pakistan", P
fails = []


def check(name, ok, got=None):
    if not ok:
        fails.append(name)
        print("FAIL", name, "->", got)


def ch(label, opts, profile=None, kind="radio"):
    d = answers.decide({"kind": kind, "label": label, "options": opts, "required": True}, profile or P, S)
    if d is None:
        return None
    if d["action"] == "choose_index":
        return opts[d["index"]]
    i = answers.pick(opts, d["patterns"])
    return opts[i] if i is not None else "NOMATCH"


def tx(label, profile=None, itype="text"):
    d = answers.decide({"kind": "text", "label": label, "input_type": itype, "required": True}, profile or P, S)
    return d and d.get("value")


def cb(label, profile=None):
    d = answers.decide({"kind": "checkbox", "label": label, "required": False}, profile or P, S)
    return d and d["action"]


def yn(label, profile=None):
    """Yes / No / None - and the radio, the text box and the tick box must agree."""
    german = label.split()[0] in ("Sind", "Haben", "Verfügen", "Ist", "Befinden", "Leben", "Benötigen")
    r = ch(label, ["Ja", "Nein"] if german else ["Yes", "No"], profile)
    r = {"Ja": "Yes", "Nein": "No"}.get(r, r)
    t = tx(label, profile)
    t = {"Ja": "Yes", "Nein": "No"}.get(t, t)
    c = {"check": "Yes", "uncheck": "No"}.get(cb(label, profile))
    if t is not None and t != r:
        return f"text box says {t}, radio says {r}"
    if c != r:
        return f"tick box says {c}, radio says {r}"
    return r


def each(title, want, labels, profile=None):
    for label in labels:
        got = yn(label, profile)
        check(f"{title}: {label}", got == want, got)


HAS = dict(P, work_permit=True, needs_sponsorship=False)

# ---- 1. the "(required)" mark and other need-words do not turn a have-question round ----
have = ["Are you legally authorized to work in Germany?", "Are you legally authorized to work in Germany?* (required)",
        "Sind Sie rechtlich befugt, in diesem Land zu arbeiten? Deutschland (required)", "German Work Permit (required)",
        "Right to work in Germany (required)", "Are you legally authorized to work in Germany? This field is required.",
        "Are you eligible to work in Germany? (required)", "Do you hold the required work permit for Germany?",
        "This position requires a valid work permit for Germany. Are you legally authorized to work in Germany?",
        "We need to know: are you legally authorized to work in Germany?",
        "Verfügen Sie über die benötigte Arbeitserlaubnis für Deutschland?", "Do you have a valid work permit?* (required)"]
each("no permit, have-question", "No", have)
each("permit, have-question", "Yes", have, HAS)
need = ["Do you need a work permit to work in Germany?", "Do you need a work permit to work in Germany? (required)",
        "Ist für Ihre Beschäftigung in Deutschland eine Arbeitserlaubnis erforderlich?", "Sind Sie auf eine Arbeitserlaubnis angewiesen?",
        "Do you have to apply for a work permit to work in Germany?", "Is a work permit necessary for you to work in Germany?",
        "Benötigen Sie eine Arbeitserlaubnis für Deutschland?"]
each("no permit, need-question", "Yes", need)
each("permit, need-question", "No", need, HAS)
check("select with a mark", ch("German Work Permit (required)", ["Please select", "Yes", "No"], kind="select") == "No")

# ---- 2. options that are whole sentences: the profile fact decides, not the wording of the question ----
A = ["Yes, I need a work permit", "No, I do not need a work permit"]
B = ["I do not need a separate work permit in this country.", "I need to obtain the relevant authorization before I can start working."]
C = ["I can work here without any restrictions", "I can't work here yet"]
for label, opts, no_permit, permit in [
        ("Do you need a work permit to work in Germany?", A, A[0], A[1]),
        ("Which statement best describes your authorization to work in the country? * (required)", B, B[1], B[0]),
        ("Which statement best describes your authorization to work in the country?", B, B[1], B[0]),
        ("What is your work authorization status for Germany * (required)", C, C[1], C[0]),
        ("What is your work authorization status for Germany", C, C[1], C[0])]:
    check(f"sentence options, no permit: {label}", ch(label, opts, kind="select") == no_permit, ch(label, opts, kind="select"))
    check(f"sentence options, permit: {label}", ch(label, opts, HAS, "select") == permit, ch(label, opts, HAS, "select"))
R = ["No, I am not willing to relocate", "Yes, I am willing to relocate"]
check("relocate options, either order", ch("Are you willing to relocate to Berlin?", R) == R[1] and
      ch("Are you willing to relocate to Berlin?", R[::-1]) == R[1], ch("Are you willing to relocate to Berlin?", R))
check("relocate options, not willing", ch("Are you willing to relocate to Berlin?", R, dict(P, willing_to_relocate=False)) == R[0])

# ---- 3. degrees ----
each("bachelor holder", "Yes", ["Do you have a Bachelor's or Master's degree?", "Haben Sie einen Bachelor- oder Masterabschluss?",
                                "Do you have a Bachelor's or Master's degree in Computer Science or a related field?",
                                "Do you have a Bachelor's degree?", "Do you have a university degree?"])
each("bachelor holder, master asked", "No", ["Do you have a Master of Science degree?", "Do you hold an M.Sc. degree?",
                                             "Do you have a university degree at Master's level?", "Do you have a postgraduate degree?",
                                             "Verfügen Sie über ein abgeschlossenes Studium (Master)?", "Do you have a Master's degree?"])
each("not in the profile", None, ["Do you have a degree in Data Science?", "Do you have a Bachelor of Science in Mechanical Engineering?",
                                  "Is your degree recognized in Germany?", "Do you have a degree from a German university?",
                                  "Are you currently enrolled in a degree programme?", "Befinden Sie sich aktuell im Studium?",
                                  "Haben Sie einen Abschluss als Fachinformatiker?", "Are you a Scrum Master?", "Do you have a PhD degree?"])
each("master holder", "Yes", ["Do you have a Master of Science degree?", "Do you have a Bachelor's degree?"],
     dict(P, degree="Master of Science in Computer Science"))

# ---- 4. work experience in general only ----
for label in ["How many years of professional Java experience do you have?",
              "How many years of professional Python development experience do you have?",
              "Wie viele Jahre Java-Berufserfahrung haben Sie?", "How many years of React experience do you have in total?",
              "How many years of professional sales experience do you have?",
              "How many years of professional experience do you have leading teams?",
              "Wie viele Jahre Führungserfahrung haben Sie insgesamt?", "How many years of work experience do you have with Java"]:
    got = (tx(label), ch(label, ["0-1 years", "2-4 years", "5+ years"], kind="select"))
    check(f"years of something not in the skills: {label}", got == (None, None), got)
for label in ["How many years of professional experience do you have?", "Wie viele Jahre Berufserfahrung haben Sie insgesamt?",
              "How many years of work experience do you have in total? (required)"]:
    check(f"total years: {label}", tx(label) == "8" and ch(label, ["0-1 years", "2-4 years", "5+ years"], kind="select") == "5+ years", tx(label))
each("more years than the profile has", "No", ["Do you have 10+ years of relevant professional experience?",
                                               "Do you have at least 10 years of relevant work experience?"])
each("fewer years than the profile has", "Yes", ["Do you have 5+ years of relevant professional experience?",
                                                 "Do you have at least 3 years of work experience?",
                                                 "Verfügen Sie über mehrjährige Berufserfahrung?"])
each("experience in something", None, ["Do you have several years of sales work experience?", "Verfügen Sie über mehrjährige SAP-Berufserfahrung?",
                                       "Verfügen Sie über mehrjährige Berufserfahrung und Führungsverantwortung?",
                                       "Do you have several years of work experience developing embedded firmware?"])

# ---- 5. sponsorship ----
each("not a need-sponsorship question", None, ["Do you have the required visa to work in Germany?", "This role requires a valid visa. Do you have one?",
                                               "Are you able to work in Germany with no sponsorship required?",
                                               "Can you work in Germany with no need for visa sponsorship?",
                                               "Do you already have a visa (no sponsorship needed)?", "Are you exempt from visa sponsorship requirements?",
                                               "Are you legally authorized to work in Germany or do you require a visa?"])
check("tick box 'I need no sponsorship' is not ticked by a rule", cb("I confirm that I need no visa sponsorship.") is None)
each("needs sponsorship", "Yes", ["Do you require visa sponsorship?", "Will you now or in the future require sponsorship for employment visa status?",
                                  "Do you require visa sponsorship? (required)", "Benötigen Sie ein Visum?"])
each("needs no sponsorship", "No", ["Do you require visa sponsorship?"], HAS)

# ---- 6. languages (fixture: German A1, English C2) ----
for label, want in [("Do you speak German or English fluently?", "Yes"), ("Do you speak either German or English at a professional level?", "Yes"),
                    ("Do you speak German and English fluently?", "No"), ("Is English your native language?", "No"),
                    ("Are you fluent in German?", "No"), ("Are you fluent in English?", "Yes"),
                    ("Are you willing to learn German (language courses are provided)?", None),
                    ("Would you be willing to improve your German language skills?", None),
                    ("Do you have experience working with German-speaking customers?", None)]:
    got = ch(label, ["Yes", "No"])
    check(f"language: {label}", got == want, got)
check("language: German labour law", ch("Haben Sie Kenntnisse im deutschen Arbeitsrecht?", ["Ja", "Nein"]) is None)
for label in ["Which languages do you speak besides English?", "What other languages do you speak besides German and English?",
              "Are you willing to learn German (language courses are provided)?"]:
    check(f"language text box: {label}", tx(label) is None, tx(label))
check("language level text box", tx("What is your level of German?") == "A1", tx("What is your level of German?"))

# ---- 7. where you live, on-site, relocating, other positions ----
each("another sense", None, ["Haben Sie Ihren Wohnsitz außerhalb Deutschlands?", "Do you live in a country outside the EU?",
                             "Are you currently based in a country other than Germany?",
                             "This position is on-site in Munich. Are you already in Munich?", "Sind Sie bereits vor Ort in Berlin ansässig?",
                             "Are you available for an on-site interview in Berlin next week?",
                             "Would you prefer a fully remote role over a hybrid one?", "Are you only interested in remote work (no hybrid)?",
                             "Have you already relocated to Germany?", "Do you need relocation assistance?",
                             "Are you currently based in Germany and open to relocating to Berlin or Munich?",
                             "Are you currently interviewing for other positions?", "Do you have other job offers at the moment?",
                             "Have you applied for other positions at our company before?", "Do you live in Berlin or Munich?"])
each("lives elsewhere", "No", ["This is a hybrid role. Are you currently located in Berlin?", "Do you currently live in Germany?",
                               "Haben Sie Ihren Wohnsitz in Deutschland?"])
each("on-site, relocating", "Yes", ["Are you willing to work on-site in Berlin three days a week?", "Are you willing to relocate to Berlin?", "Is relocation to Munich possible for you?",
                                    "The role is hybrid with three days in our Munich office. Is that ok for you?",
                                    "Are you based in Berlin or willing to relocate to Berlin?"])
DE = dict(P, country="Germany", city="Munich")
each("lives there", "Yes", ["Haben Sie Ihren Wohnsitz in Deutschland?", "Leben Sie derzeit in Deutschland?", "Do you currently live in Germany?",
                            "Do you live in Munich?"], DE)
check("lives: German city name", ch("Wohnsitz in München?", ["Ja", "Nein"], DE) == "Ja", ch("Wohnsitz in München?", ["Ja", "Nein"], DE))
each("lives: not clear", None, ["Do you currently live in the EU?"], DE)
each("lives: a part of another name is no match", None, ["Do you currently live in Indianola?"], dict(P, country="India"))
each("lives: a state of the USA is not India", "No", ["Do you currently live in Indiana?"], dict(P, country="India"))
each("lives: short country name", "No", ["Do you currently live in Austria?"], dict(P, country="US"))
each("talent pool and the like stay declined", "No", ["May we consider you for other open positions?",
                                                      "May we keep your data in our talent pool?"])

# ---- 8. text boxes that ask for something else ----
for label in ["Geburtsort", "Place of birth", "Geburtsname", "Country of birth", "Name of your current employer", "Current employer name",
              "Name des aktuellen Arbeitgebers", "Emergency contact name", "How many hours per week are you available?",
              "Wie viele Stunden pro Woche sind Sie verfügbar?", "When did you start your current job?",
              "When did you start working with .NET?", "Preferred work location", "Which location are you applying for?",
              "Bevorzugter Standort", "Wunschstandort", "Location of your current employer", "Warum möchten Sie in Ingolstadt arbeiten?",
              "What is your current salary?", "Aktuelles Gehalt", "Expected salary in USD", "Email of the employee who referred you",
              "Phone number of a reference", "Address of your current employer", "Company address"]:
    check(f"text box about something else: {label}", tx(label) is None, tx(label))
check("e-mail box of somebody else", tx("Email of the employee who referred you", itype="email") is None)
check("heard about us wins over the word LinkedIn", tx("How did you hear about us? (e.g. LinkedIn, Indeed, friend)") == P["heard_from"],
      tx("How did you hear about us? (e.g. LinkedIn, Indeed, friend)"))
for label, want in [("Date of birth", "10.01.1993"), ("Geburtsdatum", "10.01.1993"), ("Full name", "Alex Sample"), ("Name", "Alex Sample"),
                    ("E-mail (required)", P["email"]), ("Phone", P["phone"]), ("City", "Lahore"), ("Town", "Lahore"), ("Current location", "Lahore, Pakistan"),
                    ("Wohnort", "Lahore"), ("Country", "Pakistan"), ("Expected salary", "65000"), ("Gehaltsvorstellung (EUR)", "65000"),
                    ("Earliest possible start date", "01.02.2027"), ("Frühester Eintrittstermin", "01.02.2027"),
                    ("When can you start?", "01.02.2027"), ("Availability", "01.02.2027"), ("LinkedIn profile", P["linkedin"])]:
    check(f"own data still filled: {label}", tx(label) == want, tx(label))

print(f"{len(fails)} wrong" if fails else "RULES CORRECT")
sys.exit(1 if fails else 0)
