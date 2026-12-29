import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bot import cvparse

CV = '''Maria Schmidt
Frontend Developer
Berlin, Germany | maria.schmidt@example.com | +49 151 23456789
linkedin.com/in/maria-schmidt

Experience

Senior Frontend Developer, Acme GmbH
03/2021 - 02/2024
Built React and TypeScript apps with Next.js. Used Docker and AWS for deployment of the whole platform every week.

Frontend Developer, Beta AG
2017 - 2021
Vue and JavaScript single page apps, REST APIs with Node.js, Jest unit tests and CI/CD with Jenkins for all teams.

Education
2013 - 2017
B.Sc. Computer Science, TU Berlin

Skills
React, TypeScript, Vue, GraphQL, Figma

Languages
German (native), English - fluent, Spanish: basic
'''
r = cvparse.parse(CV)
p, s = r["profile"], r["skills"]
checks = [
    (p.get("first_name"), "Maria"), (p.get("last_name"), "Schmidt"), (p.get("email"), "maria.schmidt@example.com"),
    (p.get("phone"), "+4915123456789"), (p.get("city"), "Berlin"), (p.get("country"), "Germany"),
    (p.get("current_title"), "Frontend Developer"), (p.get("linkedin"), "https://linkedin.com/in/maria-schmidt"),
    (p.get("total_years"), 7),                      # 2017-01..2021-01 plus 2021-03..2024-02, rounded DOWN
    (s.get("React"), 3), (s.get("Docker"), 3), (s.get("Vue"), 4), (s.get("Node.js"), 4),
    (s.get("JavaScript"), 7),                       # implied by React/TypeScript/Vue in both jobs
    (s.get("GraphQL"), None), (s.get("Figma"), None),  # only in the skills list -> user must enter years
    ("Java" in s, False), ("Go" in s, False),
    (r["languages"], {"german": "native", "english": "C1", "spanish": "A1"}),
    ("React Developer" in r["keywords"], True), ("Java" in r["exclude_names"], True), ("React" in r["exclude_names"], False),
]
bad = [(i, got, exp) for i, (got, exp) in enumerate(checks) if got != exp]
for b in bad:
    print("FAIL", b)
print(f"CV parser: {len(checks) - len(bad)}/{len(checks)} passed")
