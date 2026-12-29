import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bot import db, config, answers
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fixture; fixture.setup()
P, S = config.get("profile"), config.get("skills")

def ch(label, opts, kind="radio", li=False):
    f = {"kind": kind, "label": label, "options": opts, "required": True}
    d = answers.decide(f, P, S, li)
    if d is None: return None
    if d["action"] == "choose_index": return opts[d["index"]]
    if d["action"] == "choose":
        i = answers.pick(opts, d["patterns"]); return opts[i] if i is not None else "NOMATCH"
    return d
def tx(label, itype="text"):
    d = answers.decide({"kind": "text", "label": label, "input_type": itype, "required": True}, P, S)
    return d and d.get("value")
def cb(label, li=False):
    d = answers.decide({"kind": "checkbox", "label": label, "required": False}, P, S, li)
    return d and d["action"]

permit_de = ["Ich habe eine uneingeschränkte Arbeitserlaubnis","Ich habe eine befristete Arbeitserlaubnis","Ich habe eine arbeitgebergebundene Arbeitserlaubnis","Ich benötige eine Arbeitserlaubnis"]
permit_en = ["I can work here without any restrictions","I can work here, but only for a limited time","I can work here, but only for my current employer","I can't work here yet"]
start_de = ["Sofort","Innerhalb von zwei Wochen","Innerhalb von einem Monat","Innerhalb von zwei Monaten","Innerhalb von drei Monaten","In mehr als drei Monaten"]
cases = [
 (ch("Welche Arbeitserlaubnis haben Sie in diesem Land (Deutschland) *", permit_de), "Ich benötige eine Arbeitserlaubnis"),
 (ch("What is your work authorization status for Germany *", permit_en), "I can't work here yet"),
 (ch("Which statement best describes your authorization to work in the country?", ["I do not need a separate work permit in this country.","I hold a valid work permit for the role I am applying for.","I need to obtain the relevant authorization before I can start working.","I am unsure."], "select"), "I need to obtain the relevant authorization before I can start working."),
 (ch("Do you currently have a valid work permit to work in Germany?", ["Yes, I am able to work from Germany","No, I would need Visa support"], "select"), "No, I would need Visa support"),
 (ch("Benötigen Sie eine Arbeitserlaubnis für Deutschland?", ["Ja","Nein"]), "Ja"),
 (ch("Do you need a work permit to work in Germany?", ["Yes","No"]), "Yes"),
 (ch("Do you have a valid work permit?", ["Yes","No"]), "No"),
 (ch("German Work Permit", ["Please select","Yes","No"], "select"), "No"),
 (ch("Sind Sie rechtlich befugt, in diesem Land zu arbeiten? Deutschland", ["Ja","Nein"]), "Nein"),
 (ch("Will you now or in the future require sponsorship for employment visa status?", ["Yes","No"]), "Yes"),
 (ch("Wie gut beherrschen Sie Deutsch *", ["Select an option","Gar nicht","Gut","Verhandlungssicher","Muttersprache oder zweisprachig"], "select"), "Gar nicht"),
 (ch("What is your level of proficiency in German *", ["Select an option","None","Conversational","Professional","Native or bilingual"], "select"), "None"),
 (ch("What is your level of proficiency in English *", ["Select an option","None","Conversational","Professional","Native or bilingual"], "select"), "Professional"),
 (ch("Wie gut sind Ihre Deutschkenntnisse?", ["Keine (Kenntnisse)","Grundkenntnisse","Gute Kenntnisse","Fließend","Verhandlungssicher","Muttersprache oder zweisprachig"]), "Grundkenntnisse"),
 (ch("Wie bewertest du deine Deutschkenntnisse für den direkten Kundenkontakt?", ["A1","A2","B1","B2","C1","C2"]), "A1"),
 (ch("Sprechen Sie Deutsch mindestens auf C1-Niveau *", ["Yes","No"]), "No"),
 (ch("Sprichst du deutsch Niveau B2 oder höher", ["Ja","Nein"]), "Nein"),
 (ch("Sprichst du englisch Niveau B2 oder höher", ["Ja","Nein"]), "Ja"),
 (ch("Are you fluent in German?", ["Yes","No"]), "No"),
 (ch("German language proficiency", ["Please select","Basic proficiency (A1–A2)","Intermediate proficiency (B1-B2)","Advanced proficiency (C1–C2)","German is my native language","No language skills"], "select"), "Basic proficiency (A1–A2)"),
 (ch("English language proficiency", ["Please select","Basic proficiency (A1–A2)","Intermediate proficiency (B1–B2)","Proficient (C2)","No language skills"], "select"), "Proficient (C2)"),
 (ch("Wie schätzen Sie Ihre Deutschkenntnisse ein?", ["Muttersprache","C2","C1","Darunter"]), "Darunter"),
 (ch("Können Sie sich vorstellen, vor Ort zu arbeiten *", ["Ja","Nein"]), "Ja"),
 (ch("Hast du einen Wohnsitz in Deutschland", ["Ja","Nein"]), "Nein"),
 (ch("Are you willing to relocate to Munich?", ["Please select","Yes","I already live in or close to Munich","No"], "select"), "Yes"),
 (ch("Are you based in Berlin or willing to relocate to Berlin *", ["Yes","No"]), "Yes"),
 (ch("Have you completed the following level of education: Bachelor's Degree *", ["Yes","No"]), "Yes"),
 (ch("Have you completed the following level of education: Master's Degree *", ["Yes","No"]), "No"),
 (ch("Do you agree that your application may also be considered for other vacant positions within the Group.", ["Yes","No"]), "No"),
 (ch("Stimmst du den AGBs von JOIN zu und hast die Datenschutzbestimmungen zur Kenntnis genommen? *", ["Ja"]), "Ja"),
 (ch("How many years of experience do you have in AI development?*", ["No experience","2-3 years","3-5 years","More than 5 years"]), None),
 (ch("How many years of commercial experience do you have with C#?", ["Less than 2 years","2–4 years","5+ years"], "select"), "5+ years"),
 (ch("How did you hear about this position?", ["Please select","Predium Website","LinkedIn Post","Employee Referral","Other"], "select"), "LinkedIn Post"),
 (ch("How did you find this position?", ["Choose One","Career Days","Empfehlung","Jobbörsen (LinkedIn, StepStone, Indeed, Monster)","LinkedIn Direktansprache (Active Sourcing)"], "select"), "Jobbörsen (LinkedIn, StepStone, Indeed, Monster)"),
 (ch("Gender", ["Please select","Male","Female","Diverse","Undefined"], "select"), "Male"),
 (ch("Salutation", ["Please choose","Not specified","Mr.","Ms.","Diverse"], "select"), "Mr."),
 (ch("country", ["Please select","Afghanistan","Germany","Pakistan"], "select"), "Pakistan"),
 (ch("Email address", ["Select an option","old@example.com","alex.sample@example.com"], "select", True), "alex.sample@example.com"),
 (ch("Which location do you prefer?", ["Choose One","Ludwigsburg, Deutschland","Hamburg, Deutschland"], "select"), None),
 (ch("Willingness to travel", ["0%","10-20%","30-40%"], "select"), None),
 (tx("Wie viele Jahre Erfahrung haben Sie mit: C#"), "8"),
 (tx("Wie viele Jahre Erfahrung haben Sie mit: Windows Presentation Foundation (WPF)"), None),
 (tx("How many years of work experience do you have with Java"), None),
 (tx("How many years of work experience do you have with JavaScript"), "8"),
 (tx("How many years of work experience do you have with Microsoft Azure"), "5"),
 (tx("Wie viele Jahre Erfahrung in dieser Branche bringen Sie mit: Regierungsverwaltung"), None),
 (tx("Wie hoch ist Ihr erwartetes Bruttojahresgehalt in EUR"), "65000"),
 (tx("What is your current location"), "Lahore, Pakistan"),
 (tx("First name *"), "Alex"), (tx("Nachname"), "Sample"), (tx("First and Last Name"), "Alex Sample"),
 (tx("E-mail address *"), "alex.sample@example.com"), (tx("Telephone number", "tel"), "+923001234567"),
 (tx("Birthday", "date"), "1993-01-10"), (tx("Geburtsdatum"), "10.01.1993"),
 (tx("Available from"), "01.02.2027"), (tx("Was hast du für eine Kündigungsfrist?"), "30 days"),
 (tx("LinkedIn"), P["linkedin"]), (tx("Postal code and city"), "54000 Lahore"), (tx("Street and house number"), P["address"]),
 (tx("Why are you suitable for this position"), None), (tx("What is the most interesting CVE you ever saw"), None),
 (tx("Company name"), None),
 (cb("Follow Acme to stay up to date with their page.", True), "uncheck"),
 (cb("Ja, Firma kann mich direkt über bestimmte zukünftige Stellen informieren."), "uncheck"),
 (cb("I consent to be contacted via text messages for this and any other job."), "uncheck"),
 (cb("Mit dem Absenden bestätige ich, dass ich die Datenschutzerklärung gelesen habe. *"), "check"),
 (cb("I consent to the collection, processing and storage of my personal data for recruitment purposes, as described in the Privacy Notice."), "check"),
 (cb("I have a disability"), None),
]
bad = [(i, got, exp) for i, (got, exp) in enumerate(cases) if got != exp]
for b in bad: print("FAIL case", b)
import datetime as dt
P2 = dict(P, start_date=(dt.date.today()+dt.timedelta(days=45)).isoformat())
d = answers.decide({"kind":"radio","label":"Ab wann können Sie anfangen *","options":start_de}, P2, S)
got = start_de[answers.pick(start_de, d["patterns"])]
print("start(45d):", got); assert got == "Innerhalb von zwei Monaten"
P3 = dict(P, start_date=(dt.date.today()+dt.timedelta(days=80)).isoformat())
d = answers.decide({"kind":"radio","label":"When can you start *","options":["Immediately","Within two weeks","Within one month","Within two months","Within three months","In more than three months"]}, P3, S)
print("start(80d):", d and d["patterns"])
print(f"{len(cases)-len(bad)}/{len(cases)} passed")
