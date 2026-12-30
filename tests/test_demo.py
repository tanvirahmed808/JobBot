"""The demo (start_demo.bat): made-up data in its own folder, labelled, read only, no bot, no other computer, no name of the real network."""
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = 5098
bad = 0


def check(name, ok, got=""):
    global bad
    bad += not ok
    print("ok  " if ok else "FAIL", name, "" if ok else f"-> {got}")




tmp = tempfile.mkdtemp(prefix="jobbot_demo_")
folder = os.path.join(tmp, "data_demo")
# a stand-in for data/: the demo must leave a folder alone that it did not make
other = os.path.join(tmp, "data"); os.makedirs(other)
with open(os.path.join(other, "users.db"), "w") as f:
    f.write("mine")
r = subprocess.run([sys.executable, "demo.py"], cwd=ROOT, env=dict(os.environ, JOBBOT_DEMO_DATA=other, JOBBOT_DEMO_PORT=str(PORT)), capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
check("a folder the demo did not make is left alone", r.returncode != 0 and open(os.path.join(other, "users.db")).read() == "mine", r.stderr[-300:])

env = dict(os.environ, JOBBOT_DEMO_DATA=folder, JOBBOT_DEMO_PORT=str(PORT), JOBBOT_DATA=other)
srv = subprocess.Popen([sys.executable, "demo.py"], cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
try:
    for _ in range(80):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{PORT}/", timeout=2).read()
            break
        except OSError:
            time.sleep(.25)
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": 1440, "height": 900})
        asked, errors, texts = [], [], []
        pg.on("request", lambda q: asked.append(q.url))
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.on("dialog", lambda d: d.accept())
        pg.goto(f"http://127.0.0.1:{PORT}/")
        pg.wait_for_timeout(2500)
        check("the demo is open without a login and says who it is", "Demo User" in pg.inner_text("body"), pg.url)
        tabs = pg.locator("nav button")
        for i in range(tabs.count()):
            if not tabs.nth(i).is_visible():
                continue
            name = tabs.nth(i).inner_text().split("\n")[0]
            tabs.nth(i).click()
            pg.wait_for_timeout(700)
            seen = pg.inner_text("body") + " " + pg.evaluate("[...document.querySelectorAll('input, textarea, select')].map(e => (e.value || '') + ' ' + (e.placeholder || '') + ' ' + (e.title || '')).join(' ')")
            texts.append(seen)
            check(f"tab {name}: the label is in view", pg.is_visible("#demoLabel") and "Demo data" in pg.inner_text("#demoLabel"))
        everything = " ".join(texts) + pg.content()
        check("the name of the real job network is nowhere, not even in the source of the page", not re.search("linkedin", everything, re.I),
              [everything[max(0, m.start() - 40):m.end() + 40] for m in re.finditer("linkedin", everything, re.I)][:3])
        check("no error on the page", not errors, errors)
        links = pg.evaluate("[...document.querySelectorAll('a[href^=http]')].map(a => a.href)")
        check("every link of a job is a made-up address (.example)", all(re.search(r"^https?://([\w.-]+\.example|www\.example\.com|127\.0\.0\.1:\d+)(/|$)", l) for l in links), links[:5])
        api = lambda path, method="POST": pg.evaluate("([p, m]) => fetch(p, { method: m, headers: { 'Content-Type': 'application/json' }, body: m === 'POST' ? '{}' : undefined }).then(async r => [r.status, await r.text()])", [path, method])
        check("Start is refused", api("/api/start")[0] == 403 and '"running":false' in api("/api/state", "GET")[1].replace(" ", ""), api("/api/start"))
        check("nothing can be changed or sent to a translator", api("/api/settings")[0] == 403 and api("/api/translate")[0] == 403)
        check("the page asked nobody but itself", all(u.startswith((f"http://127.0.0.1:{PORT}/", "data:", "blob:")) for u in asked), [u for u in asked if "127.0.0.1" not in u][:5])
        b.close()
    c = sqlite3.connect(os.path.join(folder, "1", "jobbot.db"))
    rows = c.execute("SELECT company, url FROM jobs").fetchall()
    check("all companies are made up", len(rows) > 50 and all(re.match(r"(Example|Sample|Demo|Placeholder) ", x[0]) for x in rows), rows[:3])
    check("the other data folder was neither opened nor changed", os.listdir(other) == ["users.db"] and open(os.path.join(other, "users.db")).read() == "mine", os.listdir(other))
    c.close()
finally:
    srv.terminate()
    srv.wait(10)
    shutil.rmtree(tmp, ignore_errors=True)
print("ALL OK" if not bad else f"{bad} wrong")
sys.exit(bool(bad))
