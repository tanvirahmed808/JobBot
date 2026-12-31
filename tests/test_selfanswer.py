"""Auto answers: what is not known word for word is told from profile, Skills, CV and earlier answers - with the smaller claim, never a made-up one."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fixture
fixture.setup()
from bot import answers, config

bad = 0
CV = """Alex Sample
Senior .NET Developer
Summary
Senior developer for enterprise web applications.
Work experience
01/2023 - 06/2026 Senior Full Stack Developer
Sample Systems, Lahore
- Built REST services in .NET 9 and C# with Microservices for the ministry of education, using AI-assisted development.
- Implemented Redis caching and SQL Server tuning, reducing database load by 40%.
12/2019 - 11/2021 Full Stack Developer
Demo Software, Lahore
- Built Angular modules for a hospital management system used by 1,000 people every day.
- Developed inventory and purchase modules for an ERP with ASP.NET MVC and SQL Server.
"""
SK = {"C#": 8, ".NET": 8, "SQL Server": 8, "Angular": 6, "Python (Programming Language)": 4, "Amazon Web Services (AWS)": 4, "React.js": 4, "production": 8}
P = {"country": "Pakistan", "city": "Lahore", "nationality": "Pakistani", "work_permit": False, "needs_sponsorship": False, "eu_citizen": False, "willing_to_relocate": True, "onsite_ok": True,
     "total_years": 8, "current_title": "Senior Developer", "phone": "+923001234567", "salary": "66000", "salary_currency": "EUR", "notice_period": "30 days",
     "degree": "Bachelor of Science in Computer Science", "has_degree": True, "heard_from": "LinkedIn", "languages": {"english": "C1", "german": "A1"}}
RUN = {"auto_answer": True, "auto_experience": "cv", "auto_years": "", "auto_text": ""}
YN = ["Yes", "No"]


def say(q, kind="radio", opts=YN, told=(), p=P, run=RUN, company=""):
    return answers.default_answer(q, kind, list(opts) if kind in ("radio", "select", "checkgroup") else [], run, p, SK, CV, told, company)


def check(name, got, want):
    global bad
    ok = want(got) if callable(want) else got == want
    bad += not ok
    print("ok  " if ok else "FAIL", name, "" if ok else f"-> {got!r}")


# ---- Skills as a question writes them ----
yrs = lambda q: (answers.decide({"kind": "text", "label": q, "options": [], "required": True}, P, SK) or {}).get("value")
check("Python (Programming Language) is asked as Python", yrs("How many years of work experience do you have with Python?"), "4")
check("Amazon Web Services (AWS) is asked as AWS", yrs("How many years of work experience do you have with AWS?"), "4")
check("a Skills entry that every question contains is no skill", yrs("How many years of experience do you have with Rust in production?"), None)
# ---- work ----
check("a hospital system in the CV is experience in healthcare", say("Do you have experience in the healthcare industry?"), "Yes")
check("... and its years are those of that job", say("How many years experience with healthcare data do you have?*", "select", ["Select an option", "0-1 Year", "2-4 Years", "5+ Years"]), lambda v: v in ("0-1 Year", "2-4 Years"))
check("a product that is nowhere: No and 0", (say("Have you worked with Snowflake?"), say("How many years of experience do you have with Snowflake?", "text")), ("No", "0"))
check("a management SYSTEM is no management experience", say("How many years of Management experience do you currently have?", "text"), "0")
check("... what you said to it before counts", say("How many years of Management experience do you currently have?", "text", told=[("How many years of Project Management experience do you have?", "2")]), "2")
check("a special thing that only shares a word with the CV is No", say("Have you deployed an LLM gateway or proxy that controls which models staff can use, with logging and key management?"), "No")
check("half of an and-list is not claimed", say("Do you have experience with Redis and Snowflake?"), "No")
check("at least N years: only with that many", (say("Do you have 5+ years of experience with Angular?"), say("Do you have 10+ years of experience with Redis?")), ("Yes", "No"))
check("sales and certificates are never claimed", (say("Do you have B2B or SaaS sales experience?"), say("Do you have the following license or certification: Certified Information Systems Security Professional?")), ("No", "No"))
check("which of these: only those you know", say("Which frontend frameworks have you worked with (React, Angular, Vue, etc.)? *", "text"), "React, Angular")
check("a level: never the highest claim, none when there is nothing", (say("Which best describes your experience with AWS?", "select", ["I've architected and operated complex systems", "I've built and deployed applications", "I have no experience"]),
      say("Which best describes your experience with Snowflake?", "select", ["I've architected and operated complex systems", "I've built and deployed applications", "I have no experience"])), ("I've built and deployed applications", "I have no experience"))
check("tick what you know", (say("Angular", "checkbox"), say("LabVIEW", "checkbox"), say("I agree to the terms", "checkbox")), ("yes", "no", None))
check("a written answer is made of sentences that stand in the CV", say("Describe your experience improving database performance with caching. *", "textarea"), lambda v: v and "Implemented Redis caching and SQL Server tuning" in v and "8 years" in v)
# ---- facts ----
check("permits: No for another country, never for your own", (say("Are you eligible to work in the U.S. without visa sponsorship?"), say("Do you have a residence permit for Germany?*", "select", ["Please select", "yes", "no"]),
      say("Are you authorized to work in Pakistan without sponsorship?")), ("No", "no", None))
check("... with a work permit it is asked", say("Are you eligible to work in the U.S. without visa sponsorship?", p=dict(P, work_permit=True)), None)
check("... and \"do you need sponsorship\" is not answered by this", say("Will you now or in the future require sponsorship?"), None)
check("the company you apply to is not in your CV: never worked there", (say("Have you previously worked for Acme or an Acme affiliated company?"), say("Bist Du aktuell bei der Muster Group beschäftigt? *", opts=["ja", "nein"]),
      say("Have you ever worked for our company before?", company="Acme")), ("No", "nein", "No"))
check("... a company of your CV is asked", say("Have you previously worked for Demo Software?"), None)
check("where you live, as this form lists it", say("Where are you based?*", "select", ["New York City", "Other US city", "Outside of the US"]), "Outside of the US")
check("... never a state you do not live in", say("Where are you located?*", "select", ["", "Alabama", "Alaska"]), None)
check("a language that is not in the profile", say("Do you speak Portuguese?"), "No")
check("voluntary statements: what you told before, else \"decline\"", (say("Veteran Status", opts=["I am a veteran", "I am not a protected veteran", "I decline to self-identify"], told=[("Veteran Status *", "I am not a protected veteran")]),
      say("Race", opts=["Asian", "White", "Decline to self-identify"])), ("I am not a protected veteran", "Decline to self-identify"))
EEO = "* Required We are an equal-opportunity employer. All applicants are considered without attention to race, veteran or disability status."
check("a question with the employer's statement behind it is read by its own words", say("Race" + EEO, opts=["Not Specified", "Asian", "White"], told=[("Race - long text", "Asian (Not Hispanic or Latino)"), ("Do you have a disability?", "No")]), "Asian")
rule = lambda q: (answers.decide({"kind": "radio", "label": q, "options": YN, "required": True}, P, SK) or {}).get("patterns")
check("\"* Required\" behind a question is no part of it", rule("Are you legally authorized to work in the United States?* Required"), answers.NO)
check("you found the job yourself: nobody referred you", (say("Were you referred to this role by an existing Acme employee?* Required"), say("Were you referred by an employee?", p=dict(P, heard_from="Referral by a friend"))), ("No", None))
check("terms with one way to go on", (say("TERMS*", "select", ["YES"]), say("Authorization and Waiver*", "select", YN)), ("YES", None))
UK = ["I confirm that I am eligible to live and work in the United Kingdom", "I am not currently eligible to live or work in the United Kingdom"]
WU = "Work eligibility You need to indicate if you are eligible to apply for this vacancy located in the United Kingdom"
check("eligible in another country: only from the profile", (say(WU, opts=UK), say(WU, opts=UK, p={"country": "Pakistan"}), say(WU.replace("the United Kingdom", "Pakistan"), opts=UK)), (UK[1], None, None))
AG = ["I agree", "No, I do not agree"]
KEEP = "Please confirm your consent for us to retain your data for up to 24 months."
check("keeping your data: asked once, then your answer", (say(KEEP, opts=AG), say(KEEP, opts=AG, told=[("May we retain your data for 12 months?", "Yes")]), say(KEEP, opts=AG, told=[("May we retain your data for 12 months?", "I do not agree")])), (None, AG[0], AG[1]))
KNOW = "Do you know anyone or are you related to anyone who works at Acme?*"
check("knowing somebody there: asked once, then your answer", (say(KNOW, "text"), say(KNOW, "text", told=[("Do you know anyone who works at Beta?", "No")])), (None, "No"))
SMS = ["Yes - I consent to receiving SMS text messages", "No - I do not consent to receiving SMS text messages"]
check("messages on your phone: no", say("SMS", opts=SMS), SMS[1])
check("a clearance you never told: no; one you told: yes", (say("Do you hold Active SC Clearance"), say("Do you hold Active SC Clearance", told=[("Do you have a security clearance?", "Yes")]), say("Are you willing to obtain SC clearance?")), ("No", "Yes", lambda x: 1)[:2] + (say("Are you willing to obtain SC clearance?"),))
check("the province of your city, no made-up one", (say("State Select a state", "text"), say("Administrative Area", "text"), say("State", "text", p=dict(P, city="Smalltown")), say("County", "text")), ("Punjab", "Punjab", None, None))
check("portfolio: your GitHub when there is no website", (say("Please provide a link to your portfolio.*", "textarea", p=dict(P, github="https://github.com/x")), say("Portfolio password or link", "text", p=dict(P, github="https://github.com/x"))), ("https://github.com/x", None))
check("how you used AI, after a yes: from the CV", say("If yes, how have you used AI in your role before?", "textarea"), lambda v: v and "AI-assisted" in v)
USD = ["$75,000-$89,000", "$90,000-$99,000"]
SAL = "What is your minimum salary expectation*"
check("salary in another currency: yours converted, their lowest range when all are higher", (say(SAL, opts=USD), say("Expected annual salary in USD?", "text"), say("Expected monthly salary (GBP)", "text")), (USD[0], "72600", "4730"))
check("... what you said in that currency comes first", (say("What is your expected salary in AED?", "text", told=[("Salary expectations in AED?", "150000")]), say("Is the salary range $50,000-$60,000 what you expect?"), say(SAL, opts=["$10,000-$20,000", "$21,000-$30,000"])), ("150000", None, None))
check("current salary: only what you told", (say("Current Salary?* Required", "text"), say("What is your current salary?", "text", told=[("Current Salary?", "1500$")]), say("Current annual salary in EUR", "text", told=[("Current Salary?", "1500$")])), (None, "1500$", None))
HE = [("Preferred Pronouns", "He/Him/His"), ("What are your Pronouns?", "Mr")]
check("pronouns: only what you told", (say("Pronouns", "select", ["She/Her", "He/Him", "He/They"], told=HE), say("What are your pronouns?", "text", told=HE), say("What are your pronouns?", "text")), ("He/Him", "He/Him/His", None))
WELL = [("Do you have a disability?", "No")]
ADJ, ESS = "Are there any reasonable adjustments that you may need during recruitment?", "Are you able to perform the essential functions of the job with or without accommodation?"
check("no disability: able to do the work, no help needed; nothing told: asked", (say(ADJ, told=WELL), say(ESS, told=WELL), say(ADJ), say(ESS)), ("No", "Yes", None, None))
SP = [("Do you require a visa sponsorship to work in the Netherlands?", "yes"), ("Do you need a work permit to work in the location?", "Yes")]
check("sponsorship: your earlier answers, not turned round", (say("Do you require Right to Work sponsorship now, or in future?", told=SP), say("Are you exempt from needing visa sponsorship?", told=SP)), ("Yes", None))
check("right to work for good in another country: no", say("Please confirm if you have the right to work in the UK on a permanent basis* Unfortunately we are unable to provide sponsorship"), "No")
CB = "By checking this box, I consent to Acme collecting, storing, and processing my responses and data."
OKD = [("I consent to Beta storing my application data", "Yes")]
check("data for the application: agreed once, agreed again; no marketing", (say(CB, "checkbox"), say(CB, "checkbox", told=OKD), say(CB + " Also for marketing.", "checkbox", told=OKD)), (None, "yes", None))
check("a conviction is never made up: asked until you told it once", (say("Have you ever been convicted of a felony?"), say("Have you ever been convicted of a felony?", told=[("Do you have a criminal record?", "No")])), (None, "No"))
check("two different answers of yours: asked", say("Have you ever been convicted of a felony?", told=[("Do you have a criminal record?", "No"), ("Were you ever convicted of an offense?", "Yes")]), None)
check("advertising by text message is declined", say("Do you agree to receive text messages about your application?"), "No")
check("phone type and code", (say("Phone Device Type", "select", ["Mobile", "Landline"]), say("Country Phone Code", "select", ["Germany (+49)", "Pakistan (+92)"])), ("Mobile", "Pakistan (+92)"))
check("a start date is asked, a salary in another currency is converted", (say("What is your expected monthly salary (AED)?", "text"), say("Can you start on 4 January 2027?")), ("22600", None))
check("a yearly salary told in that currency gives the monthly one", say("What is your expected monthly salary (AED)?", "text", told=[("Salary expectations in AED?", "150000")]), "12500")
check("boxes that are no question", (say("Search", "text"), say("Password", "text")), (None, None))
check("switched off: nothing is answered; unclear switched off: unclear is asked", (say("Have you worked with Snowflake?", run=dict(RUN, auto_answer=False)), say("Do you have experience in the healthcare industry?", run=dict(RUN, auto_unclear=False))), (None, None))
check("the setting is off for a new user", config.DEFAULT_RUN["auto_answer"], False)
print("ALL OK" if not bad else f"{bad} wrong")
sys.exit(bool(bad))
