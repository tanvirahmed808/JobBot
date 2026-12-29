"""What a page shows by itself is not YOUR answer. A required list whose first entry is already chosen, or a
pre-ticked circle, is asked like any other question; a search box takes only the suggestion that IS your saved
answer; a list with nothing to choose stops the job instead of asking for ever; and an upload field the site
emptied after taking the file is not "missing". Fake pages only, nothing is sent."""
import os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from bot import db, config, forms
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fixture; fixture.setup()
from playwright.sync_api import sync_playwright

P, S = config.get("profile"), config.get("skills")
bad = []
def check(name, ok, info=""):
    if not ok:
        bad.append((name, info))

HEAD = '<!doctype html><html><head><meta charset="utf-8"><title>t</title></head><body><form>'
TAIL = "</form></body></html>"
STAPLER, ZEUGNIS, SCHICHT = "Haben Sie einen Gabelstaplerschein? *", "Liegt ein Führungszeugnis vor? *", "Welche Schicht bevorzugen Sie? *"
DEFAULTS = HEAD + f"""
  <label for="a">{STAPLER}</label>
  <select id="a" name="stapler" required><option>Ja, habe ich</option><option>Nein, habe ich nicht</option></select>
  <fieldset><legend>{ZEUGNIS}</legend>
    <label><input type="radio" name="zeugnis" value="1" required checked> Ja, vorhanden</label>
    <label><input type="radio" name="zeugnis" value="2"> Nein, nicht vorhanden</label></fieldset>
  <label for="c">{SCHICHT}</label>
  <select id="c" name="schicht" required><option>Frühschicht</option><option>Spätschicht</option></select>
  <label for="d">Newsletter-Sprache</label>
  <select id="d" name="sprache"><option>Deutsch</option><option>English</option></select>""" + TAIL
shown = """() => ({stapler: document.querySelector('[name=stapler]').value, schicht: document.querySelector('[name=schicht]').value,
  zeugnis: document.querySelector('[name=zeugnis]:checked').parentNode.innerText.trim()})"""

SEARCH = lambda words: HEAD + """
  <label for="s">Bevorzugte Programmiersprache *</label>
  <input id="s" name="lang" role="combobox" aria-autocomplete="list" aria-controls="lb" required autocomplete="off">
  <ul id="lb" role="listbox"></ul>
  <script>{
    const words = %s, s = document.getElementById('s'), lb = document.getElementById('lb');
    s.addEventListener('input', () => { lb.innerHTML = '';
      if (s.value) words.filter(w => w.toLowerCase().includes(s.value.toLowerCase())).forEach(w => {
        const li = document.createElement('li'); li.setAttribute('role', 'option'); li.textContent = w;
        li.onclick = () => { s.value = w; lb.innerHTML = ''; }; lb.appendChild(li); }); });
  }</script>""" % words + TAIL

ans = lambda i: db.q("SELECT answer FROM questions WHERE id=?", (i,))[0]["answer"]
with sync_playwright() as p:
    b = p.chromium.launch(); page = b.new_context().new_page()

    # ---- a page default is not your answer ----
    q1 = db.ask(STAPLER, "text", [], None); db.answer_question(q1, "Nein")     # answered somewhere without options
    q2 = db.ask(ZEUGNIS, "text", [], None); db.answer_question(q2, "Nein")
    job = db.add_job("https://example.test/defaults", "manual")
    page.set_content(DEFAULTS)
    try:
        notes = forms.fill(page, job, P, S); check("expected three questions, the form was accepted as it was", False, notes)
    except forms.NeedAnswers as e:
        rows = {r["text"]: r for r in db.q("SELECT * FROM questions")}
        check("your answer is none of the options: asked with the options, the default is not taken",
              len(e.qids) == 3 and q1 in e.qids and q2 in e.qids and ans(q1) is None and ans(q2) is None
              and "Nein, habe ich nicht" in rows[STAPLER]["options"] and "Nein, nicht vorhanden" in rows[ZEUGNIS]["options"], e.qids)
        check("a question nobody answered is asked, its first entry is not an answer",
              SCHICHT in rows and rows[SCHICHT]["answer"] is None and "Spätschicht" in rows[SCHICHT]["options"])
        check("a list that is not required is left alone", "Newsletter-Sprache" not in rows)
    for r in db.q("SELECT id, text FROM questions WHERE answer IS NULL"):
        db.answer_question(r["id"], {STAPLER: "Nein, habe ich nicht", ZEUGNIS: "Nein, nicht vorhanden", SCHICHT: "Spätschicht"}[r["text"]])
    page.set_content(DEFAULTS); forms.fill(page, job, P, S)
    got = page.evaluate(shown)
    check("your answers are chosen", got == {"stapler": "Nein, habe ich nicht", "schicht": "Spätschicht", "zeugnis": "Nein, nicht vorhanden"}, got)

    # ---- a search box: only the suggestion that IS your answer ----
    q3 = db.ask("Bevorzugte Programmiersprache *", "text", [], None); db.answer_question(q3, "Java")
    job2 = db.add_job("https://example.test/search", "manual")
    page.set_content(SEARCH('["JavaScript", "Java", "Javanese"]')); forms.fill(page, job2, P, S)
    check("'Java' is not 'JavaScript'", page.input_value("#s") == "Java", page.input_value("#s"))
    page.set_content(SEARCH('["JavaScript", "Javanese"]'))
    try:
        forms.fill(page, job2, P, S); check("expected NeedsYou, got", False, page.input_value("#s"))
    except forms.NeedsYou as e:
        print("stops:", e)
    check("nothing from the list was taken", page.input_value("#s") in ("", "Java"), page.input_value("#s"))
    page.set_content(SEARCH('[]')); forms.fill(page, job2, P, S)
    check("no list at all: your text stays as typed", page.input_value("#s") == "Java", page.input_value("#s"))

    # ---- nothing to choose: the job is handed to you, no question that could never be answered ----
    job3 = db.add_job("https://example.test/empty", "manual")
    for name, html in [("only a placeholder", '<label for="r">Region *</label><select id="r" required><option value="">Bitte wählen</option></select>'),
                       ("no entries", '<label for="r">Bezirk *</label><select id="r" required></select>')]:
        before = len(db.q("SELECT id FROM questions"))
        page.set_content(HEAD + html + TAIL)
        try:
            forms.fill(page, job3, P, S); check(f"{name}: expected NeedsYou", False)
        except forms.NeedsYou as e:
            print("stops:", e)
        except forms.NeedAnswers as e:
            check(f"{name}: asked although there is nothing to choose", False, e.qids)
        check(f"{name}: no question was created", len(db.q("SELECT id FROM questions")) == before)

    # ---- uploads ----
    upload = lambda inner: HEAD + '<label for="fn">First name *</label><input id="fn" name="fn" required>' + inner + TAIL
    job4 = db.add_job("https://example.test/upload", "manual")
    page.set_content(upload("""<label for="f">Documents *</label><input id="f" type="file" required
        onchange="if (this.files.length) { document.getElementById('got').textContent = this.files[0].name; this.value = ''; }"><span id="got"></span>"""))
    st = {}
    n1 = forms.fill(page, job4, P, S, state=st)
    try:
        n2 = forms.fill(page, job4, P, S, state=st)      # the site emptied the field after taking the file
        check("the CV went in once", n1 == ["uploaded cv"] and "uploaded cv" not in n2 and page.inner_text("#got").endswith(".pdf"), (n1, n2))
    except forms.NeedsYou as e:
        check("a field the site emptied after the upload is not a missing file", False, str(e))

    page.set_content(upload("""<fieldset><legend>Your documents (fields marked with * are required)</legend>
        <label for="f1">CV *</label><input id="f1" type="file" required>
        <label for="f2">Cover letter</label><input id="f2" type="file">
        <label for="f3">Other documents (*.pdf, *.docx)</label><input id="f3" type="file"></fieldset>"""))
    try:
        n = forms.fill(page, job4, dict(P, cover_letter_path=""), S, state={})
        check("only the CV, the optional fields stay empty", n == ["uploaded cv"], n)
    except forms.NeedsYou as e:
        check("an optional upload does not stop the job", False, str(e))

    page.set_content(upload('<label for="f">Upload your CV or a video introduction *</label><input id="f" type="file" required>'))
    n = forms.fill(page, job4, P, S, state={})
    check("a CV field that mentions a video gets the CV", n == ["uploaded cv"], n)

    page.set_content(upload('<label for="f1">CV *</label><input id="f1" type="file" required>'
                            '<label for="f2">Introduction video *</label><input id="f2" type="file" required>'))
    try:
        forms.fill(page, job4, dict(P, intro_video_path=""), S, state={}); check("expected NeedsYou for the video", False)
    except forms.NeedsYou as e:
        print("stops:", e)
        check("a required video without a file is handed to you", "video" in str(e).lower(), str(e))
    b.close()
for x in bad:
    print("FAIL", x)
if bad:
    raise SystemExit(1)
print("PAGE DEFAULTS, SEARCH BOXES AND UPLOADS CORRECT")
