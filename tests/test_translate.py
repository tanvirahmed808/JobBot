"""English translations for the Questions tab: kept in the user's database, each text looked up once,
and nothing breaks when no translator can be reached. The online services are replaced by fakes here."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bot import config, db, translate
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fixture; fixture.setup()

calls = []
def fake(text):
    calls.append(text)
    return {"Bitte auswählen": "Please select", "Jeden Tag": "Every day"}.get(text, text)
def down(text):
    raise OSError("offline")

bad = []
def check(name, ok):
    if not ok:
        bad.append(name)

check("on by default, and can be turned off", config.get("run")["translate_questions"] is True)

translate._mymemory, translate._google = down, fake          # first service fails -> the second is used
got = translate.to_english(["Bitte auswählen", " Jeden Tag ", "60.001-65.000", "Bitte auswählen", ""])
check("translated", got == {"Bitte auswählen": "Please select", "Jeden Tag": "Every day", "60.001-65.000": "60.001-65.000"})
check("numbers are not sent anywhere", "60.001-65.000" not in calls and len(calls) == 2)

calls.clear()
translate.to_english(["Bitte auswählen", "Jeden Tag"])
check("second time comes from the database", calls == [])

translate._google = down                                      # no translator reachable
got = translate.to_english(["Bitte auswählen", "Sprachen"])
check("offline: known texts still work, unknown ones are left out", got == {"Bitte auswählen": "Please select"})
check("a failure is not remembered", db.q("SELECT 1 FROM translations WHERE src='Sprachen'") == [])

# what was tried and refused is told apart from what was not tried at all
failed = []
translate.to_english(["Sprachen", "Wohnort", "Gehalt"], failed=failed)
check("only the text that was tried counts as failed", failed == ["Sprachen"])

translate._mymemory = fake
calls.clear()
got = translate.to_english(["Ja", "Nö", "Да", "A1", "B2 - C1", "42", "+49"])
check("short words and other alphabets are translated too, levels and numbers are not",
      set(calls) == {"Ja", "Nö", "Да"} and got["A1"] == "A1" and got["42"] == "42" and got["+49"] == "+49")
# an older version kept short words as their own translation: looked up again, once
db.x("INSERT OR REPLACE INTO translations(src,en) VALUES('Ja','Ja')"); db.x("INSERT OR REPLACE INTO translations(src,en) VALUES('Bitte auswählen','Bitte auswählen')")
db.x("INSERT OR REPLACE INTO translations(src,en) VALUES('C1','C1')")
db.set_setting("translations_v2", False); calls.clear()
translate.to_english(["Ja", "Bitte auswählen", "C1"])
check("old short entries are looked up again, the rest stays", calls == ["Ja"])
check("limit per call", len(translate.to_english([f"Frage {c}" for c in "abcdef"], limit=2)) == 2)
for x in bad:
    print("FAIL", x)
if bad:
    raise SystemExit(1)
print("TRANSLATION CORRECT")
