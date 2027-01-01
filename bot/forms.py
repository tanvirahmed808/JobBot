"""Read any web form into a list of fields, and fill it using answers.decide()."""
import json
import os
import re
import time

from . import answers, config, cvparse, db

EXTRACT_JS = r"""
(rootSel) => {
  const root = rootSel ? document.querySelector(rootSel) : document.body;
  if (!root) return null;
  const txt = e => ((e && (e.innerText || e.textContent)) || '').replace(/\s+/g, ' ').trim();
  const vis = e => { if (!e) return false; const r = e.getBoundingClientRect(); const s = getComputedStyle(e);
    return s.visibility !== 'hidden' && s.display !== 'none' && r.width > 0 && r.height > 0; };
  const anyVis = e => { let p = e; for (let k = 0; k < 4 && p; k++, p = p.parentElement) if (vis(p)) return true; return false; };
  const byIds = ids => (ids || '').split(/\s+/).map(i => txt(document.getElementById(i))).filter(Boolean).join(' ');
  const optLabel = e => {
    let t = '';
    if (e.id) { const l = document.querySelector('label[for="' + CSS.escape(e.id) + '"]'); if (l) t = txt(l); }
    if (!t) { const l = e.closest('label'); if (l) t = txt(l); }
    if (!t) t = e.getAttribute('aria-label') || '';
    if (!t && e.parentElement) t = txt(e.parentElement);
    return (t || e.value || '').slice(0, 200);
  };
  // the text of a label without the hidden text of its icon ("SVGs not supported by this browser.")
  const plain = l => { if (!l.querySelector('svg')) return txt(l); const c = l.cloneNode(true); c.querySelectorAll('svg').forEach(s => s.remove()); return txt(c); };
  const labelOf = e => {
    let t = '';
    if (e.id && (e.type || '').toLowerCase() === 'file') {   // an upload button often has several labels: the one that says what the file is
      const ls = [...document.querySelectorAll('label[for="' + CSS.escape(e.id) + '"]')];
      if (ls.some(l => l.querySelector('svg')) && !ls.some(l => !l.querySelector('svg') && !l.matches('[role=button]') && txt(l))) t = byIds(e.getAttribute('aria-labelledby')) || ls.map(plain).find(Boolean) || ''; }
    if (t) return t.slice(0, 400);
    if (e.id) { const l = document.querySelector('label[for="' + CSS.escape(e.id) + '"]'); if (l) t = txt(l); }
    if (!t) t = byIds(e.getAttribute('aria-labelledby'));
    if (!t) t = e.getAttribute('aria-label') || '';
    if (!t) { const l = e.closest('label'); if (l) t = txt(l); }
    if (!t) { let p = e.parentElement;
      for (let k = 0; k < 4 && p; k++, p = p.parentElement) { const c = txt(p); if (c.length > 2 && c.length < 300) { t = c; break; } } }
    if (!t) t = e.getAttribute('placeholder') || e.getAttribute('title') || e.name || '';
    return t.slice(0, 400);
  };
  const groupLabel = (inputs) => {
    const e = inputs[0];
    // a fieldset around THIS question only: its legend is the question. A fieldset around a whole
    // section ("3. Questions") is only a heading, the question itself stands closer to the options.
    const fs = e.closest('fieldset');
    const mine = fs && [...fs.querySelectorAll('input, select, textarea')].every(i => inputs.includes(i) || i.type === 'hidden');
    if (mine) { const lg = fs.querySelector('legend'); if (lg && txt(lg)) return txt(lg); }
    const rg = e.closest('[role=radiogroup],[role=group]');
    if (rg) { const t = byIds(rg.getAttribute('aria-labelledby')) || rg.getAttribute('aria-label'); if (t) return t; }
    const foreign = p => [...p.querySelectorAll('input, select, textarea')].some(i => !inputs.includes(i) && i.type !== 'hidden');
    let p = e.parentElement, own = null;
    for (let k = 0; k < 7 && p && !foreign(p); k++, p = p.parentElement) {
      own = p;
      if (inputs.every(i => p.contains(i))) {
        let c = txt(p);
        inputs.forEach(i => { const l = optLabel(i); if (l) c = c.replace(l, ' '); });
        c = c.replace(/\s+/g, ' ').trim();
        if (c.length > 2) return c.slice(0, 400);
      }
    }
    // the question stands just before the box that holds the options
    for (let s = own && own.previousElementSibling, k = 0; s && k < 2; s = s.previousElementSibling, k++) {
      if (s.querySelector('input, select, textarea')) break;
      if (txt(s).length > 2) return txt(s).slice(0, 400);
    }
    const lg = fs && fs.querySelector('legend');
    return (lg && txt(lg)) || e.name || '';
  };
  const req = (e, label) => e.required || e.getAttribute('aria-required') === 'true' || /\*|required|erforderlich|pflicht/i.test(label);
  // a trap for robots: a field people cannot see (pushed off the page, or made invisible) that must stay empty
  const trap = (e, type) => {
    if (['file', 'radio', 'checkbox'].includes(type) || e.tagName === 'SELECT') return false;
    if (/honeypot|honey_pot|_gotcha|hp[-_]field|\bhp_|_hp\b/i.test((e.name || '') + ' ' + (e.id || '') + ' ' + (e.className || ''))) return true;
    for (let p = e, k = 0; p && k < 4; p = p.parentElement, k++) {
      const r = p.getBoundingClientRect(), s = getComputedStyle(p);
      if (r.width > 0 && (r.right + scrollX < 0 || r.bottom + scrollY < 0)) return true;
      if (k > 0 && (+s.opacity === 0 || (parseFloat(s.height) <= 1 && s.overflow === 'hidden')) && p.querySelectorAll('input, textarea, select').length === 1
          && e.tabIndex === -1) return true;
    }
    return false;
  };
  let n = Date.now() % 100000 * 1000;
  const tag = e => { if (!e.dataset.jb) e.dataset.jb = String(++n); return e.dataset.jb; };
  const fields = []; const groups = {};
  root.querySelectorAll('input, select, textarea').forEach(e => {
    const type = (e.getAttribute('type') || e.tagName).toLowerCase();
    if (['hidden', 'submit', 'button', 'image', 'reset', 'search'].includes(type) || e.disabled) return;
    if (e.closest('[data-jbskip]')) return;
    // the answer box of a captcha is not a question, and a form that is still closed (a toggle, a dialog) is not on the page yet
    if (/^(g-recaptcha-response|h-captcha-response|cf-turnstile-response|frc-captcha)/.test(e.name || e.id || '')) return;
    if (e.form && e.form.getClientRects().length === 0) return;
    if (trap(e, type)) return;
    if (type === 'radio' || (type === 'checkbox' && e.name && root.querySelectorAll('input[type=checkbox][name="' + CSS.escape(e.name) + '"]').length > 1)) {
      if (!anyVis(e)) return;
      const key = type + ':' + (e.name || tag(e));
      (groups[key] = groups[key] || []).push(e); return;
    }
    // custom dropdowns keep an invisible helper input next to the real one: it is not a question
    if (e.getAttribute('aria-hidden') === 'true' && e.tabIndex === -1 && !['file', 'radio', 'checkbox'].includes(type)) return;
    if (type === 'file') {
      let label = labelOf(e); const own = label;
      // "Attach" / "Upload" says nothing: take the heading of the upload box and the field's own name
      const g = e.closest('[role=group][aria-labelledby], [role=group][aria-label], fieldset');
      const ctx = g ? (byIds(g.getAttribute('aria-labelledby')) || g.getAttribute('aria-label') || txt(g.querySelector('legend')) || '') : '';
      const hint = (e.id || e.name || '').replace(/[_\-\[\]]+/g, ' ').trim();
      const generic = /^(attach|upload|choose( a)? file|browse|select( a)? file|add( a)? file|datei(en)? (auswählen|hochladen)|hochladen|durchsuchen|auswählen)?$/i.test(label.replace(/[*:]/g, '').trim());
      if (generic) label = (ctx + (hint ? ' [' + hint + ']' : '')).trim() || label;
      else if (ctx && !label.includes(ctx)) label = ctx + ' - ' + label;
      // required: what the field itself says. Not the heading of a box with several uploads ("fields marked with * are
      // required"), not the star of "*.pdf", not "not required".
      const mark = s => { s = s.replace(/\*\.\w+/g, ''); return !/not required|nicht erforderlich|optional|freiwillig/i.test(s) && /\*|required|erforderlich|pflicht/i.test(s); };
      const alone = !!g && g.querySelectorAll('input[type=file]').length === 1;
      const required = e.required || e.getAttribute('aria-required') === 'true' || mark(own) || (alone && label !== own && mark(ctx));
      // own: what the field itself is called. The heading of a box with several uploads ("CV and cover letter")
      // does not say which of them this one is - it only counts for a field that has no name of its own.
      fields.push({ jb: tag(e), kind: 'file', label, own, heading: generic || alone || !g, required,
        value: e.files.length ? e.files[0].name : '', accept: e.accept || '' });
      return;
    }
    if (!anyVis(e)) return;
    const label = labelOf(e);
    if (type === 'checkbox') { fields.push({ jb: tag(e), kind: 'checkbox', label, required: req(e, label), checked: e.checked }); return; }
    if (e.tagName === 'SELECT') {
      const opts = [...e.options].map(o => o.text.trim());
      const cur = e.selectedIndex > 0 || (e.selectedIndex === 0 && e.value && !/select|choose|wähl|bitte|^-*$/i.test(opts[0] || '')) ? opts[e.selectedIndex] : '';
      fields.push({ jb: tag(e), kind: 'select', label, required: req(e, label), options: opts, value: cur }); return;
    }
    const combo = e.getAttribute('role') === 'combobox' || !!e.getAttribute('aria-autocomplete');
    // a custom dropdown shows its chosen value next to the (empty) input
    const box = combo && !e.value ? (e.closest('[class*="control"]') || e.closest('[class*="select"]')) : null;
    let shown = box ? txt(box.querySelector('[class*="single-value"], [class*="singleValue"]')) : '';
    if (box && !shown) {   // several answers chosen: they stand there as chips
      const chips = [...box.querySelectorAll('[class*="multi-value"], [class*="multiValue"], [class*="MultiValue"]')];
      shown = chips.filter(c => !chips.some(o => o !== c && o.contains(c))).map(txt).filter(Boolean).join(' | ');
    }
    fields.push({ jb: tag(e), kind: e.tagName === 'TEXTAREA' ? 'textarea' : 'text', input_type: type, label,
      required: req(e, label), value: e.value || shown, shown: !e.value && !!shown, combo, maxlength: e.maxLength > 0 ? e.maxLength : 0 });
  });
  // text that belongs to ONE option only: its own wrapper, or what stands between it and the next option
  const ownText = (e, inputs, shared) => {
    const others = inputs.filter(i => i !== e);
    let box = null, p = e.parentElement;
    while (p && p !== root && !others.some(o => p.contains(o))) { box = p; p = p.parentElement; }
    let t = box ? txt(box) : '';
    if (!t) { for (let s = (box || e).nextSibling; s &&!(s.nodeType === 1 && (inputs.includes(s) || others.some(o => s.contains(o)))); s = s.nextSibling) t += ' ' + (s.textContent || ''); }
    if (shared) t = t.split(shared).join(' ');
    t = t.replace(/\s+/g, ' ').trim();
    if (!t && e.value && e.value !== 'on' && e.value.length <= 40 && !/^urn:|^\d{6,}$/.test(e.value)) t = e.value;
    return t.slice(0, 200);
  };
  const distinct = a => a.every(t => t) && new Set(a.map(t => t.toLowerCase())).size === a.length;
  Object.entries(groups).forEach(([key, inputs]) => {
    let label = groupLabel(inputs);
    const kind = key.startsWith('radio') ? 'radio' : 'checkgroup';
    let opts = inputs.map(optLabel), unreadable = false, html = '';
    if (inputs.length > 1 && !distinct(opts)) {
      // several options carry the same text: that text is the question, not an answer
      const same = new Set(opts.map(t => t.toLowerCase())).size === 1 ? opts[0] : '';
      const own = inputs.map(i => ownText(i, inputs, same));
      if (same) label = same;
      if (distinct(own)) opts = own; else unreadable = true;
      let box = inputs[0].parentElement;
      while (box && box !== root && !inputs.every(i => box.contains(i))) box = box.parentElement;
      html = ((box || inputs[0]).outerHTML || '').replace(/\s+/g, ' ').slice(0, 1700);
    }
    const sel = inputs.findIndex(i => i.checked);
    fields.push({ jb: tag(inputs[0]), kind, label, required: inputs.some(i => i.required) || /\*|required|erforderlich/i.test(label) || kind === 'radio',
      options: inputs.map((i, k) => ({ jb: tag(i), label: opts[k], checked: i.checked })), value: sel >= 0 ? opts[sel] : '', unreadable, html });
  });
  // where each field stands on the page: "If yes, which?" belongs to the question right before it
  const order = [...root.querySelectorAll('[data-jb]')];
  fields.forEach(f => { f.pos = order.findIndex(e => e.dataset.jb === f.jb); });
  return fields;
}
"""

CAPTCHA_JS = r"""
() => {
  const q = s => document.querySelector(s);
  const ts = q('[name="cf-turnstile-response"]');
  const frc = q('.frc-captcha, [class*="frc-"]');
  const rec = q('textarea[name="g-recaptcha-response"]');
  const hc = q('textarea[name="h-captcha-response"]');
  const frames = [...document.querySelectorAll('iframe')].map(f => { const s = getComputedStyle(f);
    return { s: f.src || '', h: f.getBoundingClientRect().height, vis: s.visibility !== 'hidden',
             show: s.display !== 'none' && +s.opacity > 0.1 }; }).filter(f => f.vis);
  // reCAPTCHA: a tick box you must click, or a picture puzzle that is open now. The small "protected by
  // reCAPTCHA" badge of the invisible kind is NOT something to solve: it works by itself when the form is sent.
  const tick = frames.some(f => /recaptcha/i.test(f.s) && /\/anchor/.test(f.s) && !/size=invisible/.test(f.s) && f.h > 30);
  const puzzle = frames.some(f => /recaptcha/i.test(f.s) && /\/bframe/.test(f.s) && f.h > 100);
  // hCaptcha built in without its answer field (Recruitee does this): its frame covers the page and stays
  // hidden until a picture puzzle is shown. A visible, large hCaptcha frame = a puzzle is open for you now.
  const hpuzzle = !hc && frames.some(f => /hcaptcha/i.test(f.s) && f.h > 100 && f.show);
  const pending = [];
  if (ts && (ts.value || '').length < 50) pending.push('turnstile');
  if (frc && !q('.frc-success')) pending.push('friendlycaptcha');
  if (rec && (tick || puzzle) && !(rec.value || '').length) pending.push('recaptcha');
  if ((hc && !(hc.value || '').length) || hpuzzle) pending.push('hcaptcha');
  if (q('altcha-widget') && !q('altcha-widget [data-state="verified"]')) pending.push('altcha');
  return pending;
}
"""


class NeedAnswers(Exception):
    def __init__(self, qids):
        self.qids = qids
        super().__init__(f"{len(qids)} question(s) need your answer")


class SiteClosed(Exception):
    """Another job on this site stopped at its login or robot check a short time ago: this one is not opened at all."""


class NeedsYou(Exception):
    pass


abs_path = db.abs_path


def extract(page, root=None):
    return page.evaluate(EXTRACT_JS, root) or []


def _loc(page, jb):
    return page.locator(f'[data-jb="{jb}"]').first


UPLOAD_STATE_JS = r"""([jb, id, name]) => {
  const i = document.querySelector('[data-jb="' + jb + '"]') || (id ? document.getElementById(id) : null);
  return { shown: (document.body.innerText || '').includes(name), input: !!i, files: i && i.files ? i.files.length : 0,
           error: /cannot read properties|upload (failed|error)|failed to upload|could not (be )?upload|fehler beim hochladen/i.test(document.body.innerText || '') }; }"""


OPTIONAL_RX = re.compile(r"\boptional\b|\bfreiwillig\w*|\bnot required\b|\bnicht erforderlich\b|\bif applicable\b|\bfalls zutreffend\b|\bif any\b", re.I)


# what a page says when something of its own went wrong - never the name of a field
NOT_A_QUESTION = re.compile(r"^\W*(es ist )?ein (technischer )?fehler (ist )?aufgetreten|^\W*an? (unexpected |technical )?error (has )?occurr?ed|^\W*something went wrong|"
                            r"^\W*etwas ist schief ?gelaufen|^\W*(oops|hoppla)\b", re.I)


class UploadStuck(NeedsYou):
    """The site started to send your CV to its file server and that did not work: the page has to be opened again."""


def put_file(page, jb, path, tries=3, wait_ms=500):
    """Give a file to an upload field and see that the site took it. Some sites send the file to a file server at once and
    take the field away meanwhile: when that fails (a connection that drops) the empty field comes back - then it is
    given again. True = taken (or nothing says otherwise), False = it came back empty every time."""
    name = os.path.basename(path)
    loc = _loc(page, jb)
    try:
        own_id = loc.get_attribute("id", timeout=3000) or ""
    except Exception:
        own_id = ""
    try:   # the page's own upload code must be there before the file is given
        page.wait_for_load_state("networkidle", timeout=6000)
    except Exception:
        pass
    lost = []   # sending something failed while the file was on its way (a connection that drops)
    watch = lambda r: lost.append(r.url) if r.method in ("POST", "PUT") else None
    try:
        page.on("requestfailed", watch)
    except Exception:
        watch = None
    try:
        return _put_file(page, jb, loc, own_id, path, name, tries, wait_ms, lost)
    finally:
        if watch:
            try:
                page.remove_listener("requestfailed", watch)
            except Exception:
                pass


def _put_file(page, jb, loc, own_id, path, name, tries, wait_ms, lost):
    for attempt in range(tries):
        if attempt:   # the field was drawn again and lost the bot's mark: it is found by its own id
            if not own_id:
                return False
            loc = page.locator(f'[id="{own_id}"]').first
        loc.set_input_files(path, timeout=8000)
        back_empty = False
        for tick in range(40):   # up to 20 s
            page.wait_for_timeout(wait_ms)
            try:
                st = page.evaluate(UPLOAD_STATE_JS, [jb, own_id, name])
            except Exception:
                return True
            if st["shown"] or (st["input"] and st["files"] > 0 and tick >= 8 and not st["error"]):
                return True   # its name is on the page - or a plain field that simply keeps the file
            if tick >= 3 and ((st["input"] and st["files"] == 0) or st["error"]):
                back_empty = True
                break
            if lost and not st["input"] and tick >= 5:
                break   # sending failed and the site shows no field any more
        if not back_empty:
            if lost and not st["input"]:
                return False   # the field is gone, the file never arrived: only opening the page again helps
            return True   # the field is gone and nothing complains: the site is working on the file
        page.wait_for_timeout(wait_ms * 4)
    return False


def _set_choice(page, jb):
    loc = _loc(page, jb)
    try:
        loc.check(timeout=2500)
        return
    except Exception:
        pass
    page.evaluate("""jb => { const e = document.querySelector('[data-jb="'+jb+'"]');
        const l = (e.id && document.querySelector('label[for="'+CSS.escape(e.id)+'"]')) || e.closest('label');
        (l || e).click(); if (!e.checked) e.click(); }""", jb)


def _untick(page, jb):
    page.evaluate("""jb => { const e = document.querySelector('[data-jb="'+jb+'"]'); if (!e || !e.checked) return;
        const l = (e.id && document.querySelector('label[for="'+CSS.escape(e.id)+'"]')) || e.closest('label');
        (l || e).click(); if (e.checked) e.click(); }""", jb)


def _select_index(page, f, i):
    """Choose entry i of a normal list. A list the site hides behind its own widget cannot be clicked: it is set
    directly, and read back - a list that does not take the choice must never go out with the page's own value."""
    try:
        _loc(page, f["jb"]).select_option(index=i, timeout=4000)
        return
    except Exception:
        pass
    ok = page.evaluate("""([jb, i]) => { const e = document.querySelector('[data-jb="'+jb+'"]'); if (!e || e.disabled) return false;
        e.selectedIndex = i;
        e.dispatchEvent(new Event('input', {bubbles: true})); e.dispatchEvent(new Event('change', {bubbles: true}));
        return e.selectedIndex === i; }""", [f["jb"], i])
    if not ok:
        raise RuntimeError("the list did not take the choice")


def _shown(page, f):
    """What a text field or custom dropdown shows now."""
    try:
        return page.evaluate("""jb => { const e = document.querySelector('[data-jb="'+jb+'"]'); if (!e) return '';
            if (e.value) return e.value;
            const box = e.closest('[class*="control"]') || e.closest('[class*="select"]');
            const v = box && box.querySelector('[class*="single-value"], [class*="singleValue"], [class*="multi-value"], [class*="multiValue"]');
            return v ? (v.innerText || '').replace(/\\s+/g, ' ').trim() : ''; }""", f["jb"]) or ""
    except Exception:
        return ""


# the list a custom dropdown (combobox) opens: its options, and optionally mark one of them for a click
COMBO_JS = r"""
([jb, want]) => {
  const e = document.querySelector('[data-jb="' + jb + '"]'); if (!e) return [];
  document.querySelectorAll('[data-jbopt]').forEach(o => o.removeAttribute('data-jbopt'));
  const ids = ((e.getAttribute('aria-controls') || '') + ' ' + (e.getAttribute('aria-owns') || '')).split(/\s+/).filter(Boolean);
  const box = ids.map(i => document.getElementById(i)).find(Boolean);
  const t = o => (o.innerText || '').replace(/\s+/g, ' ').trim();
  let found = box ? [...box.querySelectorAll('[role=option]')] : [];
  if (!box) {
    // a dropdown that does not say where its list is: the list carries the id of its input ("react-select-2-input" ->
    // "react-select-2-option-0"), or it stands inside the dropdown's own box
    const m = /^(.+)-input$/.exec(e.id || '');
    if (m) found = [...document.querySelectorAll('[id^="' + CSS.escape(m[1]) + '-option"]')];
    if (!found.length) {
      let c = e.closest('[class*="container"]') || e.closest('[class*="select"]');
      const menu = c && (c.querySelector('[role=listbox]') || c.querySelector('[class*="-menu"], [class*="__menu"]'));
      if (menu) found = [...menu.querySelectorAll('[role=option], [class*="-option"], [class*="__option"]')];
    }
  }
  const opts = found.filter(o => o.getBoundingClientRect().height > 0 && t(o));
  if (want !== null) { const o = opts.find(o => t(o) === want); if (o) o.setAttribute('data-jbopt', '1'); }
  return opts.map(t).slice(0, 400);
}
"""


def _combo_open(page, f):
    """Open a custom dropdown and return the options it lists ([] = it is a search box, not a list)."""
    loc = _loc(page, f["jb"])
    try:
        if loc.get_attribute("aria-expanded") != "true":
            loc.click(timeout=3000)
        page.wait_for_timeout(500)
        opts = page.evaluate(COMBO_JS, [f["jb"], None])
    except Exception:
        opts = []
    if opts:
        return opts
    # a dropdown whose input is only a 1-pixel helper: it opens when its visible box is pressed
    try:
        box = page.evaluate("""jb => { const e = document.querySelector('[data-jb="' + jb + '"]');
            const c = e && (e.closest('[class*="control"]') || e.closest('[class*="select"]'));
            if (!c) return null; const r = c.getBoundingClientRect();
            return r.width > 0 && r.height > 0 ? { x: r.x + r.width / 2, y: r.y + r.height / 2 } : null; }""", f["jb"])
        if not box:
            return []
        _loc(page, f["jb"]).scroll_into_view_if_needed(timeout=2000)
        box = page.evaluate("""jb => { const c = document.querySelector('[data-jb="' + jb + '"]').closest('[class*="control"], [class*="select"]');
            const r = c.getBoundingClientRect(); return { x: r.x + r.width / 2, y: r.y + r.height / 2 }; }""", f["jb"])
        page.mouse.click(box["x"], box["y"])
        page.wait_for_timeout(500)
        opts = page.evaluate(COMBO_JS, [f["jb"], None])
        if opts:
            f["by_box"] = True
        return opts
    except Exception:
        return []


def _combo_close(page, f):
    try:
        loc = _loc(page, f["jb"])
        if loc.get_attribute("aria-expanded") == "true" or f.get("by_box"):
            loc.press("Escape", timeout=1500)
    except Exception:
        pass
    if f.get("by_box"):
        try:
            if page.evaluate(COMBO_JS, [f["jb"], None]):   # still open: a press beside it closes it
                page.keyboard.press("Escape")
        except Exception:
            pass


def _combo_pick(page, f, label):
    """Choose one option of a custom dropdown by its exact text."""
    if not page.evaluate(COMBO_JS, [f["jb"], None]):
        _combo_open(page, f)
    page.evaluate(COMBO_JS, [f["jb"], label])
    opt = page.locator('[data-jbopt="1"]').first
    try:
        opt.click(timeout=4000)
    except Exception:
        # something lies over the list (a sticky bar, the list's own animation), or it scrolls inside a small box:
        # the option is pressed by the page itself. Then it must really show up as chosen.
        if not page.evaluate(COMBO_JS, [f["jb"], None]):
            _combo_open(page, f)
        if label not in (page.evaluate(COMBO_JS, [f["jb"], label]) or []):
            raise
        page.evaluate("""() => { const o = document.querySelector('[data-jbopt="1"]'); o.scrollIntoView({ block: 'nearest' });
            for (const t of ['pointerdown', 'mousedown', 'pointerup', 'mouseup', 'click'])
              o.dispatchEvent(new (t.startsWith('pointer') ? PointerEvent : MouseEvent)(t, { bubbles: true, cancelable: true, view: window, button: 0 })); }""")
        page.wait_for_timeout(400)
        now = answers.norm(_shown(page, f) or page.evaluate("""jb => { const e = document.querySelector('[data-jb="' + jb + '"]'); return e ? e.innerText || '' : ''; }""", f["jb"]))
        if answers.norm(label) not in now:
            raise
    page.wait_for_timeout(300)


def _suggestions(page, f, wait_ms):
    """Wait for the suggestion list of a search box. Returns the suggestions shown."""
    for _ in range(max(1, wait_ms // 400)):
        page.wait_for_timeout(400)
        opts = page.evaluate(COMBO_JS, [f["jb"], None])
        if opts and not re.match(r"(no (options|results)|keine|loading|lädt)", opts[0], re.I):
            return opts
    return []


def _fill_text(page, f, value, exact=False):
    """exact: the text is an answer YOU saved. In a search box only the suggestion that IS that answer may be
    taken ("Java" must not become "JavaScript"); the first suggestion is only good enough for profile data
    like your city, where the list words it differently ("Lahore, Punjab, Pakistan")."""
    loc = _loc(page, f["jb"])
    same = lambda a, b: re.sub(r"\s+", " ", a).strip().lower() == re.sub(r"\s+", " ", b).strip().lower()
    not_listed = NeedsYou(f"your answer '{value[:60]}' is not in the list that '{f['label'][:80]}' offers - nothing was guessed")
    if f.get("maxlength") and len(value) > f["maxlength"]:
        value = value[: f["maxlength"]]
    if f.get("combo") and not f.get("linkedin"):
        # search box with suggestions (city, school ...): type like a person, then take a suggestion.
        # No suggestion for "City, Country"? Many of these only know the city.
        for text in dict.fromkeys([value] if exact else [value, value.split(",")[0].strip()]):
            try:
                loc.click(timeout=3000)
                page.keyboard.press("Control+A")
                page.keyboard.press("Delete")
                page.keyboard.type(text, delay=35)
                found = _suggestions(page, f, 5000)
                take = next((o for o in found if same(o, text)), None) if exact else (found[0] if found else None)
                if take is None and found and re.fullmatch(r"\+\d{1,4}", text.strip()):
                    # a dialling code: "+92" IS "Pakistan (+92)" - when exactly one entry of the list carries that code
                    code = [o for o in found if re.search(r"(?<![\d+])\+?\s?" + text.strip()[1:] + r"(?!\d)", o) and "+" in o]
                    take = code[0] if len(code) == 1 else None
                if found and take is None:
                    page.keyboard.press("Control+A")
                    page.keyboard.press("Delete")
                    raise not_listed
                if take is not None:
                    page.evaluate(COMBO_JS, [f["jb"], take])
                    page.locator('[data-jbopt="1"]').first.click(timeout=4000)
                    page.wait_for_timeout(300)
                    return
            except NeedsYou:
                raise
            except Exception:
                pass
        # no list at all: it behaves like a plain text field, the typed text stays
    try:
        loc.fill(value, timeout=4000)
    except Exception:
        loc.click(timeout=3000)
        page.keyboard.press("Control+A")
        page.keyboard.type(value, delay=20)
    if f.get("combo"):
        # autocomplete field: pick the first suggestion if a list opens (for an answer you saved: only the same text)
        try:
            page.wait_for_timeout(1200)
            opts = page.locator('[role=listbox] [role=option], [role=option]')
            if opts.first.is_visible(timeout=800):
                if exact:
                    texts = [t for t in opts.all_inner_texts()]
                    hit = next((k for k, t in enumerate(texts) if same(t, value)), None)
                    if hit is None:
                        raise not_listed
                    opts.nth(hit).click(timeout=3000)
                else:
                    page.keyboard.press("ArrowDown")
                    page.keyboard.press("Enter")
        except NeedsYou:
            raise
        except Exception:
            pass
    try:
        loc.dispatch_event("change")
        loc.blur(timeout=1000)
    except Exception:
        pass


def self_answer(label, kind, labels, run, profile, skills, company=""):
    """The bot's own answer to a question nobody answered yet (setting "auto_answer"), or None = ask."""
    if not (run or {}).get("auto_answer"):
        return None
    return answers.default_answer(label, kind, labels, run, profile, skills, config.cv_text(), db.told(), company)


def answer_open(run, profile, skills):
    """Questions that wait on the Questions tab and that the bot can answer now, because you changed your profile, Skills or
    CV, or switched on "Answer new questions by itself": answered the same way as on a form. Their jobs go back into the
    queue. Returns how many."""
    n = 0
    for row in db.q("SELECT id, text, kind, options FROM questions WHERE answer IS NULL OR answer=''"):
        labels = json.loads(row["options"] or "[]")
        f = {"kind": row["kind"], "label": row["text"], "options": labels, "required": True, "input_type": "text"}
        own, how = None, "from your profile"
        try:
            d = answers.decide(f, profile, skills)
            if d and d["action"] == "text" and not labels:
                own = d["value"]
            elif d and d["action"] in ("choose", "choose_index"):
                i = d["index"] if d["action"] == "choose_index" else answers.pick(labels, d["patterns"])
                own = labels[i] if i is not None else None
            elif d and d["action"] in ("check", "uncheck"):
                own = "yes" if d["action"] == "check" else "no"
            if own is None:
                own, how = self_answer(row["text"], row["kind"], labels, run, profile, skills), "by itself"
        except Exception as e:
            db.log(f"open question {row['id']}: {str(e)[:120]}", "debug")
        if own is None or not str(own).strip():
            continue
        db.answer_question(row["id"], own)
        db.log(f"ANSWERED {how}: \"{row['text'][:90]}\" = {str(own)[:60]} (change it on the Questions tab)")
        db.improved(f"answered {how} instead of waiting for you: \"{row['text'][:110]}\" = {str(own)[:60]}")
        n += 1
    return n


# ---- "Employment" and "Education" blocks: company, title and dates of a job you had, not of the one you apply for ----
H_COMPANY = r"((name of )?(the )?|your |last |latest |most recent |previous )*(company|employer)( name)?|arbeitgeber|firma|unternehmen"
H_TITLE = r"(your )?(job |position )?(title|position|role)|positionsbezeichnung|jobtitel"
H_EDU = r"school( name)?|university|institution( name)?|college|degree( type)?|discipline|field of study|major|hochschule|abschluss|studiengang"
H_DATE = r"(start|end|from|to)( date)?( ?\(?(month|year|mm/yyyy)\)?)?"
H_NOW = r"(this is my )?(current|present)(ly)? (role|job|position|employer)|(i )?(am )?(currently|still) (work|employed)( here| in this role)?|i currently work (here|in this role)"
H_MORE = r"location|city|country|(job |role )?(description|summary)|responsibilities|reason for leaving|employment type|gpa|grade"
MONTH_NAMES = [("january", "januar"), ("february", "februar"), ("march", "märz"), ("april", "april"), ("may", "mai"), ("june", "juni"), ("july", "juli"),
               ("august", "august"), ("september", "september"), ("october", "oktober"), ("november", "november"), ("december", "dezember")]


def past_fields(fields, profile):
    """{jb: what belongs there} for the fields of such blocks: ("text", value), ("month", n), ("year", n), ("date", (y, m)), ("check", bool),
    ("skip",) = leave it, ("ask",) = the CV does not tell it. The first block gets the newest job of the CV sent with this form."""
    name = lambda f: re.sub(r"\W*\b(required|erforderlich)\b\W*$", "", re.sub(r"\s+(select\b|please (select|choose)|choose\b).*$", "", re.sub(r"\s+", " ", f["label"]).strip().lower())).strip(" *:")
    rows = sorted([f for f in fields if f["kind"] in ("text", "select", "checkbox", "textarea")], key=lambda f: f.get("pos", 0))
    is_ = lambda f, rx: bool(re.fullmatch(rx, name(f)))
    blocks, cur = [], None
    for i, f in enumerate(rows):
        near = rows[i + 1:i + 4]
        if is_(f, H_COMPANY) and any(is_(n, H_TITLE) or is_(n, H_DATE) for n in near) or \
                is_(f, H_TITLE) and not (cur and cur["kind"] == "job" and not any(is_(x, H_TITLE) for x in cur["f"])) and any(is_(n, H_COMPANY) for n in near[:1]) and any(is_(n, H_DATE) for n in rows[i + 1:i + 6]):
            if not (cur and cur["kind"] == "job" and len(cur["f"]) == 1 and is_(cur["f"][0], H_TITLE)):
                cur = {"kind": "job", "f": []}; blocks.append(cur)
        elif is_(f, H_EDU):
            if not (cur and cur["kind"] == "edu" and not any(is_(x, H_DATE) for x in cur["f"])):
                cur = {"kind": "edu", "f": []}; blocks.append(cur)
        elif not any(is_(f, rx) for rx in (H_TITLE, H_DATE, H_NOW, H_MORE)):
            cur = None
        if cur is not None:
            cur["f"].append(f)
    blocks = [b for b in blocks if any(is_(x, H_DATE) for x in b["f"])]
    out = {}
    if not blocks:
        return out
    try:
        jobs, studies = cvparse.history(abs_path(profile.get("cv_path")))
    except Exception as e:
        db.log(f"jobs of the CV could not be read: {str(e)[:100]}", "debug")
        jobs, studies = [], []
    count = {"job": 0, "edu": 0}
    for b in blocks:
        mine, k = (jobs if b["kind"] == "job" else studies), count[b["kind"]]
        count[b["kind"]] += 1
        e = mine[k] if k < len(mine) else None
        tick = any(is_(x, H_NOW) for x in b["f"])
        for f in b["f"]:
            n, v = name(f), None
            if b["kind"] == "job" and is_(f, H_COMPANY):
                v = ("text", e["company"]) if e else ("ask",)
            elif b["kind"] == "job" and is_(f, H_TITLE):
                v = ("text", e["title"]) if e else ("ask",)
            elif is_(f, H_NOW):
                v = ("check", e["end"] is None) if e else None
            elif is_(f, H_DATE):
                if not e:
                    v = ("ask",)
                else:
                    first = bool(re.match(r"start|from", n))
                    ym = e["start"] if first else e["end"]
                    if ym is None and tick:
                        v = ("skip",)        # "current role" is ticked instead
                    else:
                        ym = ym or (time.localtime().tm_year, time.localtime().tm_mon)      # no such box: until today
                        v = ("month", ym[1]) if "month" in n else ("year", ym[0]) if "year" in n and "/" not in n else ("date", ym)
            if v:
                out[f["jb"]] = v
    return out


def _past(f, v, labels):
    """The decision (as answers.decide gives it) for a field of past_fields(); None = ask."""
    if v[0] == "ask":
        return None
    if v[0] == "check":
        return {"action": "check" if v[1] else "uncheck"}
    if v[0] == "text":
        words = [v[1]]
    elif v[0] == "month":
        words = [*MONTH_NAMES[v[1] - 1], MONTH_NAMES[v[1] - 1][0][:3], f"{v[1]:02d}", str(v[1])]
    elif v[0] == "year":
        words = [str(v[1])]
    else:
        y, m = v[1]
        words = [f"{y}-{m:02d}-01" if f.get("input_type") == "date" else f"{y}-{m:02d}" if f.get("input_type") == "month" else f"{m:02d}/{y}"]
    if f["kind"] in ("select", "radio"):
        low = [l.strip().lower() for l in labels]
        i = next((low.index(w.lower()) for w in words if low.count(w.lower()) == 1), None)
        return None if i is None else {"action": "choose_index", "index": i}
    return {"action": "text", "value": words[-2] if v[0] == "month" else words[0]}


def fill(page, job_id, profile, skills, root=None, linkedin=False, keep_prefilled=True, state=None):
    """Fill every field we can. Raises NeedAnswers if a required field is unknown, and NeedsYou if a field is one only you
    can do (a file the bot does not have, a password, a list it cannot read) - after everything else is filled, so that
    in the tab that stays open for you only that field is left.
    `state` remembers what was already uploaded for this job. Returns list of notes."""
    notes, pending, stuck = [], [], []   # stuck: why a field is left for you
    state = state if state is not None else {}
    done = state.setdefault("uploaded", set())
    fields = extract(page, root)

    # 1) uploads first (many sites reset the form after an upload)
    cv_done = "cv" in done
    uploaded = False
    fed = state.setdefault("fed", set())   # upload fields that got their file: some sites empty the field again
    fed_jb, fed_names = state.setdefault("fed_jb", set()), state.setdefault("fed_names", set())

    def was_fed(i, f):
        # the same element, the same place and name - also when the site now writes the file name into the label
        return f["jb"] in fed_jb or (i, f["label"]) in fed or any(j == i and f["label"].startswith(l) for j, l in fed) \
            or any(n in f["label"] for n in fed_names)
    may_skip = lambda f: bool(re.search(r"not required|nicht erforderlich|optional|freiwillig", f["label"], re.I))
    run_set = db.get_setting("run") or {}
    skip_optional = run_set.get("skip_optional", True) is not False
    file_fields = [f for f in fields if f["kind"] == "file"]
    decided = [answers.decide(f, profile, skills, linkedin) for f in file_fields]
    cv_field = any(d["action"] == "file" and d["which"] == "cv" for d in decided)
    for i, f in enumerate(file_fields):
        if f.get("value") or was_fed(i, f):
            continue
        d = decided[i]
        # an upload field without a name of its own gets the CV - only if no field on the page IS the CV field
        if d["action"] == "skip" and not cv_done and not cv_field and (len(file_fields) == 1 or i == 0) \
                and not re.search(r"photo|foto|bild|picture|avatar|image|certificate|zeugnis|video", f["label"], re.I) \
                and not (f.get("accept") or "").strip().lower().startswith("image/"):
            d = {"action": "file", "which": "cv"}
        if d["action"] == "file" and d["which"] in done:
            continue
        if d["action"] == "file":
            path = abs_path(profile.get({"cv": "cv_path", "cover": "cover_letter_path", "video": "intro_video_path"}[d["which"]]))
            if not path or not os.path.exists(path):
                if d["which"] == "cv":
                    raise NeedsYou(f"CV file not found: {path}")
                if d["which"] == "video" and f.get("required") and not may_skip(f):
                    stuck.append(f"required upload the bot has no file for: {f['label'][:80]}")
                continue
            try:
                if not put_file(page, f["jb"], path):
                    if d["which"] == "cv":
                        raise UploadStuck("the site did not take your CV (its file server did not answer) - nothing was sent")
                    raise RuntimeError("the site did not take the file")
                uploaded = True
                done.add(d["which"])
                fed.add((i, f["label"]))
                fed_jb.add(f["jb"])
                fed_names.add(os.path.basename(path))
                cv_done = cv_done or d["which"] == "cv"
                notes.append(f"uploaded {d['which']}")
            except (NeedsYou, UploadStuck):
                raise
            except Exception as e:
                notes.append(f"upload failed ({d['which']}): {str(e)[:80]}")
        elif f.get("required") and not may_skip(f):
            stuck.append(f"required upload the bot has no file for: {f['label'][:80]}")
    if uploaded:
        page.wait_for_timeout(5000)
        fields = extract(page, root)

    # 2) everything else
    was_set = state.setdefault("set", {})   # custom fields the bot filled for this job, and what they showed after it
    near = lambda a, b: bool(a.strip() and b.strip()) and (answers.norm(a) in answers.norm(b) or answers.norm(b) in answers.norm(a))
    # "If yes, which ones?" comes after everything else: what it follows must be answered first
    company = next((r["company"] for r in db.q("SELECT company FROM jobs WHERE id=?", (job_id,))), "") or ""
    follow = lambda f: bool(f["kind"] in ("text", "textarea", "select") and answers.FOLLOW_UP.search(answers.question(f["label"])))
    fields.sort(key=follow)
    past = {} if linkedin else past_fields(fields, profile)     # LinkedIn fills its own list of jobs from your account
    given = {}   # {place on the page: the answer the bot gave there}
    if state.get("insist"):
        # LinkedIn did not go on: a box it needs is not marked as required. Now every empty one counts as required.
        skip_optional = False
    for f in fields:
        kind = f["kind"]
        if kind == "file":
            continue
        if past.get(f["jb"]) == ("skip",):
            continue
        unread = False
        if follow(f) and run_set.get("auto_answer") and not f.get("value"):
            before = [x for x in fields if x["kind"] != "file" and not follow(x) and x.get("pos", -1) < f.get("pos", -1)]
            last = max(before, key=lambda x: x["pos"]) if before else None
            if last and answers.not_applicable(f["label"], given.get(last["pos"]) or last.get("value")):
                if kind != "select":
                    if f.get("required") or linkedin:
                        _fill_text(page, f, "N/A", exact=True)
                        db.log(f"\"{f['label'][:90]}\" = N/A (the question before it was answered with No)")
                    continue
                na = answers.pick(answers.option_labels(f), [r"^\W*(n\s?/\s?a|not applicable|none|nicht zutreffend|entfällt)\W*$"])
                if na is not None:
                    _select_index(page, f, na)
                    continue
        if kind == "text" and f.get("combo") and not linkedin and f["label"] in was_set:
            # filled on an earlier pass. A search box now lists suggestions when it is clicked, a list of several
            # answers no longer offers the one that was taken: looking again would turn it into a new question.
            if not f.get("value") or near(f["value"], was_set[f["label"]]):
                continue
        if f.get("html"):
            db.log(f"unusual markup of the question '{f['label'][:60]}': {f['html']}", "debug")
        if f.get("unreadable"):
            # the options cannot be told apart, so any choice would be a guess
            if f.get("required") or linkedin:
                stuck.append(f"could not read the options of the question '{f['label'][:80]}' - nothing was guessed")
            continue
        if kind == "text" and f.get("combo"):
            f["linkedin"] = linkedin
            if not linkedin:
                # a custom dropdown is a list of fixed answers, exactly like a normal select: read the list,
                # so the question is asked with its real options and answered by choosing one of them
                opts = _combo_open(page, f)
                _combo_close(page, f)
                if opts:
                    kind = "select"
                    f.update(kind="select", options=opts, combo_select=True)
                elif f.get("shown") and f.get("required"):
                    unread = True   # a dropdown that shows a value, but its list cannot be read
        labels = answers.option_labels(f)
        try:
            d = _past(f, past[f["jb"]], labels) if f["jb"] in past else answers.decide(f, profile, skills, linkedin)
        except NeedsYou as e:
            stuck.append(str(e))
            continue
        listed = kind in ("select", "radio", "checkgroup")
        # Outside LinkedIn an option that is already chosen is the page's own default (the first entry of a
        # list, a pre-ticked circle) - not something you chose. For a required question it does not count.
        page_default = listed and not linkedin and bool(f.get("required"))
        no_options = NeedsYou(f"the list of '{f['label'][:80]}' has no options to choose from yet - choose there yourself")
        can_choose = any(l.strip() and not re.match(answers.PLACEHOLDER, l, re.I) for l in labels)
        try:
            if unread and d is None:
                # what it shows is the page's own choice, not yours - and there are no options to ask you with
                raise NeedsYou(f"could not read the list of '{f['label'][:80]}' - choose there yourself")
            if d is None:
                has_value = bool(f.get("value")) or (kind == "checkbox" and f.get("checked"))
                years_q = bool(re.search(r"years?\b|jahre", f["label"], re.I))
                junk = bool(answers.NO_QUESTION.match(f["label"])) and f.get("input_type") != "password" \
                    and not re.search(r"pass ?wor[dt]|kennwort", f["label"], re.I)
                if not f["label"].strip() or not db.qkey(f["label"]) or junk:
                    if f.get("required") and not has_value:
                        raise NeedsYou("a required field has no readable label" + (f" (it only says \"{f['label'].strip()[:40]}\")" if junk else ""))
                    continue
                if has_value and keep_prefilled and not page_default and not (linkedin and years_q):
                    continue
                if not f.get("required") and not linkedin:
                    continue
                # setting "skip_optional": a question the form does not insist on is left empty instead of asked -
                # one that calls itself optional, and on LinkedIn every field that is not marked as required
                if skip_optional and not has_value and (OPTIONAL_RX.search(f["label"]) or not f.get("required")):
                    continue
                if kind == "checkgroup" and not f.get("required"):
                    continue
                if listed and not can_choose:
                    raise no_options   # asking would never end: there is nothing you could answer
                if f.get("input_type") == "password" or re.search(r"^\W*(re-?enter |repeat |confirm |new |choose (a |your )?|create (a |your )?)?(pass ?word|passwort|kennwort)\b", f["label"], re.I):
                    # a password is never asked on the Dashboard, never kept with the answers and never typed from them
                    raise NeedsYou("the form wants a password (it makes an account while you apply) - type it yourself in the open tab")
                if NOT_A_QUESTION.search(f["label"]):
                    # the box sits next to an error message of the page: that is no question to put to you
                    raise NeedsYou(f"the page shows an error of its own next to a required field (\"{f['label'][:100]}\") - look at the open tab")
                if f["jb"] in past:
                    raise NeedsYou(f"the form asks for a job or school of yours that the CV does not tell clearly (\"{f['label'][:60]}\") - fill it in the open tab")
                own = self_answer(f["label"], kind, labels, run_set, profile, skills, company)
                if own is not None:
                    # setting "Answer new questions by itself": your default is kept with your answers (Questions tab:
                    # seen there and changed there), and from here on the question is answered like any other
                    qid = db.ask(f["label"], kind, labels, None)
                    db.x("UPDATE questions SET answer=? WHERE id=? AND (answer IS NULL OR answer='')", (own, qid))
                    db.log(f"ANSWERED by your default: \"{f['label'][:90]}\" = {own[:60]} (change it on the Questions tab)")
                    given[f.get("pos")] = own
                    db.improved(f"answered by your default instead of asking: \"{f['label'][:110]}\" = {own[:60]}", job_id)
                    d = answers.decide(f, profile, skills, linkedin)
                if d is None:
                    if stuck:
                        continue   # you finish this form yourself anyway: no question about it on the Dashboard
                    qid = db.ask(f["label"], kind, labels, job_id)
                    pending.append(qid)
                    continue
            a = d["action"]
            if a == "text":
                given[f.get("pos")] = d["value"]
                if linkedin and f.get("value") and re.search(r"phone|telefon|mobil", f["label"], re.I):
                    continue  # LinkedIn keeps the number without country code next to its own code selector
                if f.get("value", "").strip() != d["value"].strip():
                    _fill_text(page, f, d["value"], exact=bool(d.get("bank")))
                    if f.get("combo") and not linkedin:
                        now = _shown(page, f)
                        if unread and not near(now, d["value"]) and not near(now, d["value"].split(",")[0]):
                            raise NeedsYou(f"could not choose '{d['value'][:60]}' in the list of '{f['label'][:80]}' - choose there yourself")
                        was_set[f["label"]] = now or d["value"]
            elif a in ("choose", "choose_index"):
                only = lambda text: answers.pick(labels, ["^" + re.escape(text.strip()) + "$"])
                # an answer of YOURS: what you answered for exactly these options comes before your general answer
                here = db.options_answer(f["label"], labels) if a == "choose" and d.get("bank") else None
                saved = here
                i = d["index"] if a == "choose_index" else only(here) if here else answers.pick(labels, d["patterns"])
                if i is None and not here:
                    # the rule fits none of these options. Use what YOU answered - and only if it IS one of the options.
                    here = db.options_answer(f["label"], labels)
                    saved = here or db.bank_answer(f["label"])
                    if saved:
                        i = only(saved)
                if i is not None:
                    given[f.get("pos")] = labels[i]
                if i is None:
                    if f.get("value") and keep_prefilled and not saved and not page_default:
                        continue
                    own = None if here else self_answer(f["label"], kind, labels, run_set, profile, skills, company)
                    if own in labels and (f.get("required") or linkedin):
                        # what you usually say is not in this list ("LinkedIn"): the entry that says the same ("Other")
                        i = labels.index(own)
                        given[f.get("pos")] = own
                        db.log(f"ANSWERED by itself: \"{f['label'][:90]}\" = {own[:60]}")
                if i is None:
                    if f.get("required") or linkedin:
                        if here:
                            raise NeedsYou(f"your answer '{here[:60]}' is not one of the options of '{f['label'][:80]}' - nothing was guessed")
                        if not can_choose:
                            raise no_options
                        if stuck:
                            continue
                        if saved:
                            # The question has an answer, but this form offers other options. Answered before the
                            # bot knew any options? Then that question is opened again, with the options. Else it
                            # is asked once more for these options, and your earlier answer stays for the other forms.
                            qid = db.reask(f["label"], kind, labels, job_id) or db.ask_options(f["label"], kind, labels, job_id)
                            pending.append(qid)
                        else:
                            pending.append(db.ask(f["label"], kind, labels, job_id))
                    continue
                if kind == "select":
                    if f.get("value") == labels[i]:
                        pass
                    elif f.get("combo_select"):
                        _combo_pick(page, f, labels[i])
                        was_set[f["label"]] = labels[i]
                    else:
                        _select_index(page, f, i)
                else:
                    _set_choice(page, f["options"][i]["jb"])
                    if kind == "checkgroup" and not linkedin:
                        # your answer is this box: one that the page had ticked by itself must not go out with it
                        for k, o in enumerate(f["options"]):
                            if k != i and o.get("checked"):
                                _untick(page, o["jb"])
            elif a == "check":
                if not f.get("checked"):
                    _set_choice(page, f["jb"])
            elif a == "uncheck":
                if f.get("checked"):
                    _untick(page, f["jb"])
        except NeedAnswers:
            raise
        except NeedsYou as e:
            stuck.append(str(e))   # this one is yours; the fields after it are filled all the same
        except Exception as e:
            if f.get("required") and not OPTIONAL_RX.search(f["label"]) and not linkedin and d is not None and d["action"] in ("choose", "choose_index"):
                # a required choice that could not be set would go out with whatever the page had chosen
                stuck.append(f"could not set '{f['label'][:80]}' - set it yourself ({str(e)[:60]})")
                continue
            notes.append(f"could not fill '{f['label'][:50]}': {str(e)[:80]}")
    if stuck:
        more = list(dict.fromkeys(stuck))
        raise NeedsYou(more[0] + "".join(" | also: " + x[:120] for x in more[1:4]) + " - the rest of this page is filled in")
    if pending:
        raise NeedAnswers(sorted(set(pending)))
    return notes


# ---- a code the site e-mails you before it takes the application ("security code", "verification code") ----
# The bot cannot read your e-mail: it asks for the code on the Dashboard, you type it there, the bot puts it in.
CODE = db.PerUser(lambda: {"want": "", "value": ""})   # each user's bot waits for its own code
stop_check = lambda: False   # the runner puts its Stop here
code_from_mail = lambda site, since: ""   # the runner puts the mailbox reader here (setting "read_mail")
CODE_WORDS = r"security.?code|verification.?code|confirmation.?code|sicherheits.?code|bestätigungs.?code|verifizierungs.?code|one[- ]time (code|pass)|\botp\b"
CODE_JS = r"""(words) => { const rx = new RegExp(words, 'i');
  document.querySelectorAll('[data-jbcode]').forEach(e => e.removeAttribute('data-jbcode'));
  const vis = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 && !e.disabled && !e.readOnly; };
  const ins = [...document.querySelectorAll('input')].filter(e => vis(e) && !/^(hidden|file|checkbox|radio|submit|button|password|email|date)$/.test(e.type));
  const said = e => { const l = e.labels && e.labels[0] ? e.labels[0].innerText : ''; return [e.id, e.name, e.placeholder, e.getAttribute('aria-label') || '', e.autocomplete || '', l].join(' '); };
  let hit = ins.filter(e => rx.test(said(e)) || /one-time-code/.test(e.autocomplete || ''));
  if (!hit.length && rx.test(document.body.innerText || '')) {
    const ones = ins.filter(e => e.maxLength === 1);   // one box per character, named only by the text above them
    if (ones.length >= 4) hit = ones; }
  hit.forEach((e, i) => e.setAttribute('data-jbcode', String(i)));
  return { n: hit.length, each: hit.length > 1 && hit.every(e => e.maxLength === 1), empty: hit.filter(e => !e.value).length }; }"""


def code_step(page):
    """Is the page asking for a code it e-mailed you? {'n': boxes, 'each': one character per box, 'empty': ...} or None."""
    try:
        info = page.evaluate(CODE_JS, CODE_WORDS)
    except Exception:
        return None
    return info if info and info["n"] else None


def wait_code(page, what, minutes, status_cb=None):
    """Wait until you typed the code on the Dashboard. Returns it, '' when you typed it into the page yourself
    (the boxes are full or gone), or None when the time is over."""
    CODE.update(want=what[:120], value="")
    began = time.time()
    deadline, look = began + max(0.2, float(minutes)) * 60, began + 15
    try:
        while time.time() < deadline and not stop_check():
            if CODE["value"]:
                return CODE["value"]
            if time.time() >= look:   # your mailbox, if you let the bot read it: the code is taken from the site's mail
                look = time.time() + 20
                found = code_from_mail(what, began - 120)
                if found:
                    db.log(f"security code for {what[:60]}: taken from your mailbox")
                    return found
            info = code_step(page)
            if not info or not info["empty"]:
                return ""
            if status_cb:
                status_cb(f"SECURITY CODE: {what[:80]} e-mailed you a code - type it on the Dashboard (the bot waits {int(minutes)} min)")
            page.wait_for_timeout(2000)
        return None
    finally:
        CODE.update(want="", value="")


def type_code(page, code):
    """Put the code into the boxes code_step() marked. True when they hold it afterwards."""
    info = code_step(page)
    if not info:
        return False
    boxes = page.locator("[data-jbcode]")
    if info["each"]:
        for i, ch in enumerate(code[:info["n"]]):
            box = page.locator(f'[data-jbcode="{i}"]').first
            box.click(timeout=4000)
            box.press_sequentially(ch, delay=60)
    else:
        boxes.first.fill(code, timeout=6000)
    page.wait_for_timeout(500)
    got = "".join(page.evaluate("() => [...document.querySelectorAll('[data-jbcode]')].sort((a, b) => a.dataset.jbcode - b.dataset.jbcode).map(e => e.value)"))
    return got.replace(" ", "") == code


def snapshot(page):
    """What stands in the form right now, as [[question, answer]]: shown to you when you finish the job in your own
    browser. Never a password, never an empty box."""
    out = []
    for f in extract(page):
        label, kind = re.sub(r"\s+", " ", f.get("label") or "").strip(), f["kind"]
        if f.get("input_type") == "password" or kind == "file" or not label or re.search(r"pass ?wor[dt]|kennwort", label, re.I):
            continue
        if kind == "checkbox":
            value = "tick it" if f.get("checked") else ""
        elif kind == "checkgroup":
            value = ", ".join(o["label"] for o in f["options"] if o.get("checked"))
        else:
            value = f.get("value") or ""
        if str(value).strip():
            out.append([label[:300], str(value)[:4000]])
    return out


def wait_captcha(page, minutes, status_cb=None):
    """Never solves a captcha. Waits for auto-pass or for YOU to solve it in the browser window."""
    deadline = time.time() + max(0.2, minutes) * 60
    first = True
    while True:
        try:
            pend = page.evaluate(CAPTCHA_JS)
        except Exception:
            pend = []
        if not pend:
            return True
        if time.time() > deadline:
            return False
        if first:
            # give invisible/auto captchas a moment before bothering the user
            page.wait_for_timeout(8000)
            first = False
            continue
        if status_cb:
            status_cb(f"CAPTCHA ({', '.join(pend)}) - please solve it in the bot's browser window")
        page.wait_for_timeout(3000)


COOKIE_JS = r"""() => {
  const REJECT = /^(alle )?(ablehnen|reject( all)?|decline( all)?|deny( all)?|refuse( all)?|nur (notwendige|erforderliche|essenzielle|technisch)\b.*|only (necessary|essential|required)\b.*|(accept|use|allow) (only )?(necessary|essential|required)\b.*|necessary( cookies)? only|essential( cookies)? only|essen[zt]ielle\b.*|(alle )?cookies ablehnen.*|continue without (accepting|consent).*|(weiter|fortfahren) ohne\b.*|ohne (einwilligung|zustimmung)\b.*)$/i;
  const SAVE = /^((auswahl|einstellungen|settings|selection|preferences|choices) )?(speichern|save|bestätigen|confirm)( (auswahl|einstellungen|settings|selection|preferences|my choices|choices))?$/i;
  const ACCEPT = /^(alle[s]? )?(akzeptieren|accept|zustimmen|agree|allow|erlauben|einverstanden|verstanden|ok(ay)?|got it|i agree|i accept)( all| alle)?( cookies)?$|^(alle )?cookies (akzeptieren|zulassen|erlauben|annehmen)$/i;
  const BOX = /cookie|borlabs|onetrust|usercentrics|didomi|klaro|ccm-|\bcmp\b|gdpr|consent[-_ ]?(banner|manager|dialog|modal|layer|box|bar|popup)/i;
  const roots = [document];
  document.querySelectorAll('*').forEach(e => { if (e.shadowRoot) roots.push(e.shadowRoot); });
  const cands = [];
  roots.forEach(r => r.querySelectorAll('button, a, [role=button], input[type=button], input[type=submit]').forEach(e => {
    const b = e.getBoundingClientRect(); if (!b.width || !b.height) return;
    const t = ((e.innerText || e.value || e.getAttribute('aria-label') || '') + '').replace(/\s+/g, ' ').trim();
    if (!t || t.length > 60 || e.closest('form[data-jbform]')) return;
    let inBox = r !== document;
    for (let p = e; p && p.nodeType === 1 && !inBox; p = p.parentElement) inBox = BOX.test((p.id || '') + ' ' + (typeof p.className === 'string' ? p.className : ''));
    cands.push({ e, t, inBox }); }));
  // "no thanks" first; a banner that only offers "save my choice" or "accept" is closed with that - only inside a cookie box
  const hit = cands.find(c => REJECT.test(c.t)) || cands.find(c => c.inBox && SAVE.test(c.t)) || cands.find(c => c.inBox && ACCEPT.test(c.t));
  if (!hit) return '';
  hit.e.click(); return hit.t; }"""


def dismiss_cookies(page):
    """Close the cookie banner so it does not cover the page. True if one was closed."""
    try:
        if page.evaluate(COOKIE_JS):
            page.wait_for_timeout(700)
            return True
    except Exception:
        pass
    return False
