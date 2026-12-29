"""English translation of form questions for the Questions tab.

Only the text of a question and of its options is sent to a free online translator - never your
profile or answers. Every translation is kept in your own database, so each text is sent once.
The bot itself does not use translations: it always works with the original text of the form.
"""
import html
import json
import re
import time
import urllib.parse as up
import urllib.request as ur

from . import db


def _get(url):
    with ur.urlopen(ur.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=8) as r:
        return json.loads(r.read().decode("utf-8"))


def _mymemory(text):
    d = _get("https://api.mymemory.translated.net/get?" + up.urlencode({"q": text[:480], "langpair": "Autodetect|en"}))
    out = (d.get("responseData") or {}).get("translatedText") or ""
    if "DISTINCT LANGUAGES" in out.upper():  # the text is English already
        return text
    if str(d.get("responseStatus")) != "200" or not out or "MYMEMORY WARNING" in out.upper():
        raise RuntimeError(out[:80] or "no translation")
    return html.unescape(out)


def _google(text):
    d = _get("https://translate.googleapis.com/translate_a/single?" + up.urlencode(
        {"client": "gtx", "sl": "auto", "tl": "en", "dt": "t", "q": text[:1500]}))
    out = "".join(part[0] for part in d[0] if part and part[0])
    if not out:
        raise RuntimeError("no translation")
    return out


def to_english(texts, limit=40, seconds=20, failed=None):
    """{original: english} for every text that is known. At most `limit` new texts are looked up per
    call; if the translators cannot be reached, the texts simply stay untranslated. A text that was
    tried and refused is added to the list `failed` (the ones after it were not tried at all)."""
    texts = list(dict.fromkeys(t.strip() for t in texts if t and t.strip()))
    if not db.get_setting("translations_v2"):
        # an older version kept every short text ("Ja", "Nö", words in other alphabets) as its own translation
        for r in db.q("SELECT src FROM translations WHERE src=en"):
            if any(ch.isalpha() for ch in r["src"]) and not re.search(r"[A-Za-zÀ-ÿ]{3,}", r["src"]):
                db.x("DELETE FROM translations WHERE src=?", (r["src"],))
        db.set_setting("translations_v2", True)
    out = {}
    for t in texts:
        r = db.q("SELECT en FROM translations WHERE src=?", (t,))
        if r:
            out[t] = r[0]["en"]
    todo = [t for t in texts if t not in out]
    end, new = time.time() + seconds, 0
    for t in todo:
        if not any(ch.isalpha() for ch in t) or re.fullmatch(r"[A-Ca-c][12](\s*[-/]\s*[A-Ca-c][12])?", t):
            en = t  # numbers, ranges, "A1": nothing to translate
        elif new >= limit or time.time() > end:
            continue
        else:
            en = None
            for service in (_mymemory, _google):
                try:
                    en = service(t).strip()
                    break
                except Exception:
                    continue
            if en is None:
                if failed is not None:
                    failed.append(t)
                break  # no translator reachable now: try again the next time the tab is opened
            new += 1
        db.x("INSERT OR REPLACE INTO translations(src,en) VALUES(?,?)", (t, en))
        out[t] = en
    return out
