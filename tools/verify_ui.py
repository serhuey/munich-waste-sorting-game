#!/usr/bin/env python3
"""
A local form for verifying objects.

    python3 verify_ui.py            # opens http://127.0.0.1:8765 in the browser
    python3 verify_ui.py --port 9000 --no-open

Why: editing JSON by hand for several dozen objects means typos in container
ids that only the build catches. Here destinations are checkboxes built from
data/places.json, so there is no way to pick a container that does not exist.

What the form does NOT do: decide for you. The sign button puts your name and
today's date — exactly the same claim as by hand, and just as false if you have
not opened the AWM page.

Standard library only. Listens on 127.0.0.1 only: it is a desktop tool, not a
service.
"""

import argparse, datetime, importlib.util, json, os, shutil, sys, tempfile, threading, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
DRAFTS = os.path.join(REPO, "data", "drafts")
ITEMS = os.path.join(REPO, "data", "items")

spec = importlib.util.spec_from_file_location("build_data", os.path.join(HERE, "build_data.py"))
bd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bd)


def draft_names():
    if not os.path.isdir(DRAFTS):
        return []
    return sorted(f[:-5] for f in os.listdir(DRAFTS)
                  if f.endswith(".json") and not f.startswith("_"))


def draft_path(item_id):
    return os.path.join(DRAFTS, item_id + ".json")


def load_draft(item_id):
    return bd.load_json(draft_path(item_id))


def save_draft(item_id, data):
    """Writes through a temporary file: a break halfway leaves no broken JSON."""
    fd, tmp = tempfile.mkstemp(dir=DRAFTS, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, draft_path(item_id))


def validate(item_id, raw):
    places, containers, fatal = bd.load_places(REPO)
    if fatal:
        return fatal
    path, snapshot = bd.newest_snapshot(REPO)
    index = {e["key"]: e for e in snapshot["entries"]} if snapshot else {}
    today = datetime.date.today()
    # places must be passed: otherwise the form would miss a destination out of
    # reach at the tier, the build would not — and the person would learn of it only after signing.
    return bd.check_item(raw, item_id, containers, index, today, today,
                         bd.languages(REPO), places=places)


def state():
    places, containers, fatal = bd.load_places(REPO)
    queue = []
    for name in draft_names():
        raw = load_draft(name)
        src = raw.get("source") or {}
        signed = bool(src.get("verified_on") and src.get("verified_by"))
        queue.append({"id": name, "tier": raw.get("tier"), "signed": signed,
                      "term": (raw.get("labels") or {}).get("de") or name,
                      "problems": len(validate(name, raw))})
    return {
        "places": places or [],
        "langs": bd.languages(REPO),
        "queue": queue,
        "in_game": len([f for f in os.listdir(ITEMS) if f.endswith(".json")
                        and not f.startswith("_")]) if os.path.isdir(ITEMS) else 0,
        "other": [{"id": e["id"], "title": e["title"], "signed": e["signed"]} for e in other_entries()],
        "today": datetime.date.today().isoformat(),
        "fatal": fatal,
    }


def promote(item_id):
    raw = load_draft(item_id)
    problems = validate(item_id, raw)
    if problems:
        return {"ok": False, "problems": problems}
    os.makedirs(ITEMS, exist_ok=True)
    shutil.move(draft_path(item_id), os.path.join(ITEMS, item_id + ".json"))
    return {"ok": True}


# ------------------------------------------------------------------ “Other”
# Signatures outside the draft queue: the places, objects in the game with a new
# unsigned source, the finale, the 2027 notices. Each entry is a file and a list
# of signature “slots” in it; the form shows what exactly the person confirms
# and writes the name and date into the same fields the build checks.

PLACES_FILE = os.path.join(REPO, "data", "places.json")
FINALE_FILE = os.path.join(REPO, "data", "finale", "christbaum.json")
NOTICES_FILE = os.path.join(REPO, "data", "notices.json")
CHANGED = "_changed_after_signature"


def _write_json(path, data):
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, path)


def _de(m):
    return (m or {}).get("de") or (m or {}).get("en") or ""


def _container_names():
    places = bd.load_json(PLACES_FILE)["places"]
    return {c["id"]: _de(c["labels"]) for p in places for c in p["containers"]}


def _dests(holder, names):
    out = []
    for d in holder.get("destinations") or []:
        d = d if isinstance(d, dict) else {"id": d}
        tail = (" until %s" % d["until"]) if d.get("until") else (" from %s" % d["from"]) if d.get("from") else ""
        out.append(names.get(d["id"], d["id"]) + tail)
    return ", ".join(out)


def _window(w):
    """A window as a person reads it: the last day inclusive."""
    last = (bd.iso(w["until"]) - datetime.timedelta(days=1)).isoformat() if w.get("until") else "…"
    return "%s – %s" % (w.get("from", "…"), last)


def other_entries():
    """Everything awaiting a signature outside data/drafts/: id, title, file, slots."""
    out = []
    # the places: one signature, the confirmed_by field
    src = bd.load_json(PLACES_FILE).get("_source") or {}
    out.append({"id": "places", "title": "Places and containers", "file": PLACES_FILE,
                "slots": [["_source"]], "signed": bool((src.get("confirmed_by") or "").strip())})
    # objects in the game with at least one unsigned source, or with a text that
    # changed after the signature: the old name is still there, but it stands
    # under words its owner has not read
    for name in sorted(os.listdir(ITEMS)) if os.path.isdir(ITEMS) else []:
        if not name.endswith(".json") or name.startswith("_"):
            continue
        raw = bd.load_json(os.path.join(ITEMS, name))
        slots = [["source"]] + [["sources", i] for i in range(len(raw.get("sources") or []))]
        unsigned = [sl for sl in slots if not (_at(raw, sl).get("verified_by") or "").strip()]
        if unsigned or raw.get(CHANGED):
            out.append({"id": "item:" + raw["id"], "title": "In the game: " + _de(raw.get("labels")),
                        "file": os.path.join(ITEMS, name), "slots": slots, "signed": False})
    for path, title in ((FINALE_FILE, "Finale: the tree"), (NOTICES_FILE, "The 2027 notice")):
        if not os.path.exists(path):
            continue
        raw = bd.load_json(path)
        slots = ([["sources", i] for i in range(len(raw.get("sources") or []))]
                 if path == FINALE_FILE else [["_source"]])
        signed = not raw.get(CHANGED) and all((_at(raw, sl).get("verified_by") or "").strip() for sl in slots)
        out.append({"id": "finale" if path == FINALE_FILE else "notices", "title": title,
                    "file": path, "slots": slots, "signed": signed})
    return out


def _at(raw, slot):
    node = raw
    for k in slot:
        node = node[k]
    return node


def other_detail(entry_id):
    entry = next((e for e in other_entries() if e["id"] == entry_id), None)
    if entry is None:
        return None
    raw = bd.load_json(entry["file"])
    names = _container_names()
    summary, hints = [], []
    if raw.get(CHANGED):
        hints.append(raw[CHANGED])
        hints.append("signed before the change: " + "; ".join(
            "%s, %s" % (_at(raw, sl).get("verified_by") or "nobody", _at(raw, sl).get("verified_on") or "no date")
            for sl in entry["slots"]))
    if entry_id == "places":
        hints.append(raw["_source"].get("note") or "")
        for p in raw["places"]:
            cs = ", ".join(_de(c["labels"]) + ((" from " + c["from"]) if c.get("from") else "")
                           + ((" until " + c["until"]) if c.get("until") else "") for c in p["containers"])
            summary.append("Tier %s · %s: %s" % (p["tier"], _de(p["labels"]), cs))
    elif entry_id.startswith("item:"):
        for v in raw["variants"]:
            for h in (v.get("parts") or [v]):
                label = _de(h.get("labels")) or _de(raw.get("labels"))
                summary.append("%s → %s" % (label, _dests(h, names)))
        # Every text the player sees, at every level: a change may sit in one
        # variant only, and a signature covers what was shown here.
        for name, h in _explained(raw):
            summary += _every_language(name, h["explanation"])
    elif entry_id == "finale":
        summary.append("Season " + raw.get("season", ""))
        for r in raw["routes"]:
            when = ("all year" if r.get("year_round") else "not allowed" if r.get("illegal")
                    else "; ".join(_window(w) for w in r.get("windows") or []))
            summary.append("%s — %s" % (_de(r["labels"]), when))
            summary += _every_language(_de(r["labels"]), r.get("rule"))
        summary.append("Scenes: " + ", ".join(raw.get("scenes") or []))
    elif entry_id == "notices":
        for n in raw.get("intro") or []:
            summary += _every_language("Intro %s" % _window(n), n["text"])
        for n in raw.get("notices") or []:
            summary += _every_language("Notice %s" % _window(n), n["text"])
    sources = []
    for sl in entry["slots"]:
        src = _at(raw, sl)
        if entry_id == "places":
            sources.append({"slot": sl, "authority": "page", "reference": "The places and their containers",
                            "url": src.get("url"), "verified_by": src.get("confirmed_by", ""),
                            "verified_on": src.get("confirmed_on", "")})
        elif raw.get(CHANGED):
            # An earlier signature is not carried over: it has to be given again.
            sources.append(dict(src, slot=sl, verified_by="", verified_on=""))
        else:
            sources.append(dict(src, slot=sl))
    return {"id": entry_id, "title": entry["title"], "summary": summary,
            "hints": [h for h in hints if h], "sources": sources}


def _every_language(name, texts):
    """One line per language: a signature covers the words that were shown."""
    return ["%s, %s: %s" % (name, lang, texts[lang]) for lang in bd.languages(REPO)
            if ((texts or {}).get(lang) or "").strip()]


def _explained(raw):
    """The object, its variants and their parts — those that carry an explanation."""
    out = [("Explanation", raw)]
    for v in raw["variants"]:
        out.append(("Explanation for “%s”" % _de(v.get("labels")), v))
        out += [("Explanation for “%s”" % _de(p.get("labels")), p) for p in v.get("parts") or []]
    return [(name, h) for name, h in out if h.get("explanation")]


def other_save(entry_id, body):
    entry = next((e for e in other_entries() if e["id"] == entry_id), None)
    if entry is None:
        return {"ok": False, "problems": ["no such entry"]}
    if entry_id == "places":
        # places.json is typed by hand — one container per line. Rewriting it with
        # json.dump would reformat the whole file for two fields, so only those
        # are changed, right in the text.
        s = (body.get("sources") or [{}])[0]
        with open(PLACES_FILE, encoding="utf-8") as f:
            text = f.read()
        text = _set_field(text, "confirmed_by", s.get("verified_by", ""))
        text = _set_field(text, "confirmed_on", s.get("verified_on", ""), after="confirmed_by")
        json.loads(text)                      # never write what does not parse
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(PLACES_FILE), suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, PLACES_FILE)
        return {"ok": True, "problems": other_problems(entry_id)}
    raw = bd.load_json(entry["file"])
    if raw.get(CHANGED):
        # All of it or nothing: the fields arrive empty, and writing them half
        # filled would erase the earlier signature and drop the object from the game.
        given = [s for s in body.get("sources") or []
                 if (s.get("verified_by") or "").strip() and (s.get("verified_on") or "").strip()]
        if len(given) < len(entry["slots"]):
            return {"ok": False, "problems": ["confirm every source first — nothing has been written"]}
        del raw[CHANGED]            # the new signature covers the changed text
    for s in body.get("sources") or []:
        src = _at(raw, s["slot"])
        src["verified_by"], src["verified_on"] = s.get("verified_by", ""), s.get("verified_on", "")
    _write_json(entry["file"], raw)
    return {"ok": True, "problems": other_problems(entry_id)}


def _set_field(text, key, value, after=None):
    import re
    line = re.compile(r'("%s"\s*:\s*)"[^"]*"' % key)
    if line.search(text):
        return line.sub(lambda m: m.group(1) + json.dumps(value, ensure_ascii=False), text, count=1)
    anchor = re.compile(r'("%s"\s*:\s*"[^"]*")(,?)' % after)
    m = anchor.search(text)
    indent = text[text.rfind("\n", 0, m.start()) + 1:m.start()]
    return text[:m.end(1)] + ',\n%s"%s": %s' % (indent, key, json.dumps(value, ensure_ascii=False)) + m.group(2) + text[m.end():]


def other_problems(entry_id):
    """What the build will say: whether it is signed, and whether anything else is broken."""
    if entry_id == "places":
        _, _, fatal = bd.load_places(REPO)
        src = bd.load_json(PLACES_FILE).get("_source") or {}
        return fatal + ([] if (src.get("confirmed_by") or "").strip() else ["not confirmed"])
    if entry_id.startswith("item:"):
        item_id = entry_id[5:]
        raw = bd.load_json(os.path.join(ITEMS, item_id + ".json"))
        return validate(item_id, raw)
    if entry_id == "finale":
        data, problems = bd.load_finale(REPO)
        raw = bd.load_json(FINALE_FILE)
        return problems + ([] if bd.signed(raw.get("sources")) else ["has an unsigned source"])
    if entry_id == "notices":
        _, problems = bd.load_notices(REPO, datetime.date.today())
        raw = bd.load_json(NOTICES_FILE)
        return problems + ([] if bd.signed([raw.get("_source") or {}]) else ["the source is not signed"])
    return []


PAGE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Verifying objects</title>
<style>
:root{color-scheme:light dark;--line:#8883;--accent:#2f6fb0;--ok:#1f8a4c;--bad:#c0392b}
*{box-sizing:border-box}
body{margin:0;font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;
  display:grid;grid-template-columns:290px 1fr;height:100vh}
aside{border-right:1px solid var(--line);overflow:auto;padding:12px}
main{overflow:auto;padding:18px 22px 60px;max-width:820px}
h1{font-size:15px;margin:0 0 12px;text-transform:uppercase;letter-spacing:.05em;opacity:.65}
h2{font-size:19px;margin:0 0 2px}
h3{font-size:12px;text-transform:uppercase;letter-spacing:.05em;opacity:.6;margin:22px 0 8px}
.q{padding:7px 9px;border-radius:7px;cursor:pointer;display:flex;gap:8px;align-items:baseline}
.q:hover{background:#8881}
.q.active{background:var(--accent);color:#fff}
.q .t{font-size:11px;opacity:.6}
.q .dot{width:7px;height:7px;border-radius:50%;background:var(--bad);flex:0 0 auto}
.q.ready .dot{background:var(--ok)}
label{display:block;margin:0 0 10px}
label>span{display:block;font-size:12px;opacity:.65;margin-bottom:3px}
small.help{display:block;font-size:11px;opacity:.5;margin-top:2px}
input[type=text],textarea,select{width:100%;padding:7px 9px;border:1px solid var(--line);
  border-radius:6px;font:inherit;background:transparent;color:inherit}
textarea{min-height:56px;resize:vertical}
.row{display:flex;flex-wrap:wrap;gap:0 12px}.row>*{flex:1 1 170px}
.box{border:1px solid var(--line);border-radius:9px;padding:12px;margin-bottom:12px}
.box.quiet{border-style:dashed;opacity:.85}
.hint{background:#8881;border-radius:8px;padding:10px 12px;margin-bottom:14px;font-size:13px}
.hint b{display:block;font-size:11px;text-transform:uppercase;letter-spacing:.05em;opacity:.6}
.dest{display:flex;flex-wrap:wrap;gap:6px}
.dest label{margin:0;display:inline-flex;align-items:center;gap:5px;border:1px solid var(--line);
  border-radius:20px;padding:4px 11px;cursor:pointer;font-size:13px}
.dest label:has(input:checked){background:var(--accent);color:#fff;border-color:transparent}
.dest label span{display:inline;font-size:13px;opacity:1;margin:0}
.place{font-size:11px;text-transform:uppercase;letter-spacing:.04em;opacity:.55;margin:9px 0 4px}
.inline{display:inline-flex;gap:6px;align-items:center;margin-right:14px}
button{font:inherit;padding:8px 15px;border-radius:7px;border:1px solid var(--line);
  background:transparent;color:inherit;cursor:pointer}
button.primary{background:var(--accent);color:#fff;border-color:transparent}
button.link{border:0;padding:2px 0;color:var(--accent);text-decoration:underline}
.bar{position:sticky;bottom:0;padding:12px 0;display:flex;gap:10px;align-items:center;
  background:Canvas;border-top:1px solid var(--line);margin-top:22px}
.msg{font-size:13px}.msg.bad{color:var(--bad)}.msg.ok{color:var(--ok)}
ul.problems{margin:8px 0 0;padding-left:18px;color:var(--bad);font-size:13px}
a{color:var(--accent)}
.empty{opacity:.6;padding:40px 0}
</style></head><body>
<aside><h1>Queue <span id="counts"></span></h1><div id="queue"></div>
<h1 style="margin-top:22px">Other</h1><div id="other"></div></aside>
<main id="main"><div class="empty">Pick an object on the left.</div></main>
<script>
let S = null, cur = null, draft = null;

// The variant code is never shown to the player — the engine needs it to tell
// versions of an object apart inside the file. No need to type it: it is made from the name.
const UMLAUTS = {'ä':'ae','ö':'oe','ü':'ue','ß':'ss','é':'e','è':'e','á':'a','à':'a'};
const slug = text => (text || '').toLowerCase().split('')
  .map(ch => UMLAUTS[ch] || ch).join('')
  .replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '').slice(0, 24);

const api = async (p, body) => {
  const r = await fetch(p, body ? {method:'POST', body: JSON.stringify(body)} : {});
  return r.json();
};
const el = (t, a = {}, kids = []) => {
  const n = document.createElement(t);
  for (const [k, v] of Object.entries(a)) {
    if (k === 'class') n.className = v;
    else if (k.startsWith('on')) n.addEventListener(k.slice(2), v);
    else if (k === 'html') n.innerHTML = v;
    else if (v !== null && v !== false) n.setAttribute(k, v === true ? '' : v);
  }
  for (const k of [].concat(kids)) n.append(k);
  return n;
};

async function boot() { S = await api('/api/state'); renderQueue(); }

// “Other”: signatures outside the draft queue. A green dot means all signed.
function renderOther() {
  const box = document.getElementById('other');
  box.textContent = '';
  for (const o of S.other || []) {
    box.append(el('div', {
      class: 'q' + (o.signed ? ' ready' : '') + ('other:' + o.id === cur ? ' active' : ''),
      onclick: () => openOther(o.id)
    }, [el('span', {class: 'dot'}), el('span', {}, o.title)]));
  }
}

async function openOther(id) {
  cur = 'other:' + id;
  draft = null;
  const d = await api('/api/other/' + id);
  renderQueue();
  const m = document.getElementById('main');
  m.textContent = '';
  m.append(el('h2', {}, d.title));
  for (const h of d.hints) m.append(el('div', {class: 'hint'}, [el('b', {}, 'important'), h]));
  m.append(el('h3', {}, 'what you confirm'));
  m.append(el('ul', {}, d.summary.map(line => el('li', {}, line))));
  m.append(el('h3', {}, 'signature'));
  d.sources.forEach((src, i) => m.append(sourceBlock(src, d.sources.length > 1 ? 'source ' + (i + 1) : 'source', true)));
  const msg = el('div', {class: 'msg', id: 'msg'});
  m.append(el('div', {class: 'bar'}, [
    el('button', {class: 'primary', onclick: async () => {
      const r = await api('/api/other/' + id, {sources: d.sources.map(x => ({slot: x.slot, verified_by: x.verified_by || '', verified_on: x.verified_on || ''}))});
      S = await api('/api/state'); renderQueue();
      showProblems(r.problems);
      flash(!r.ok ? 'not saved — see below'
        : r.problems.length ? 'saved, but the build is not happy yet — see below' : 'saved and signed', !r.ok || r.problems.length > 0);
    }}, 'save signatures'), msg]));
  m.append(el('div', {id: 'problems'}));
  showProblems(d.problems);
}

function showProblems(list) {
  const box = document.getElementById('problems');
  box.textContent = '';
  if (list.length) box.append(el('ul', {class: 'problems'}, list.map(p => el('li', {}, p))));
  else box.append(el('div', {class: 'msg ok'}, 'passes the check'));
}

function renderQueue() {
  renderOther();
  document.getElementById('counts').textContent = '· in the game ' + S.in_game;
  const q = document.getElementById('queue');
  q.textContent = '';
  for (const d of S.queue) {
    q.append(el('div', {
      class: 'q' + (d.problems === 0 ? ' ready' : '') + (d.id === cur ? ' active' : ''),
      onclick: () => openItem(d.id)
    }, [el('span', {class: 'dot'}), el('span', {}, d.term), el('span', {class: 't'}, 't' + d.tier)]));
  }
}

async function openItem(id) {
  cur = id;
  draft = await api('/api/draft/' + id);
  renderQueue();
  render();
}

// The languages come from the server, which reads them from data/i18n/ — the
// same list the build checks the texts against.
const emptyTexts = () => Object.fromEntries(S.langs.map(l => [l, '']));
const translations = () => S.langs.filter(l => l !== 'de');
const languageName = l => new Intl.DisplayNames(['en'], {type: 'language'}).of(l);

function allContainers() {
  const out = [];
  for (const p of S.places) for (const c of p.containers) out.push({...c, place: p.labels.de});
  return out;
}

function destPicker(holder) {
  const wrap = el('div');
  for (const p of S.places) {
    wrap.append(el('div', {class: 'place'}, p.labels.de));
    const row = el('div', {class: 'dest'});
    for (const c of p.containers) {
      const on = (holder.destinations || []).some(d => (typeof d === 'string' ? d : d.id) === c.id);
      const box = el('input', {type: 'checkbox', ...(on ? {checked: true} : {})});
      box.addEventListener('change', () => {
        let list = (holder.destinations || []).map(d => typeof d === 'string' ? d : d.id);
        list = box.checked ? [...new Set([...list, c.id])] : list.filter(x => x !== c.id);
        holder.destinations = list;
      });
      row.append(el('label', {}, [box, el('span', {}, c.labels.de)]));
    }
    wrap.append(row);
  }
  return wrap;
}

function textField(obj, key, title, opts = {}) {
  const i = el('input', {type: 'text', value: obj[key] || '',
                         ...(opts.placeholder ? {placeholder: opts.placeholder} : {})});
  i.addEventListener('input', () => { obj[key] = i.value; if (opts.onInput) opts.onInput(); });
  if (opts.hint) return el('label', {}, [el('span', {}, title), i, el('small', {class: 'help'}, opts.hint)]);
  return el('label', {}, [el('span', {}, title), i]);
}

// An optional explanation: for a variant, how it differs from its neighbour;
// for a part, why it goes exactly there. An empty field must not turn into an
// empty object: the gate would rightly demand every language of it.
function optionalReason(holder, title) {
  const box = el('div', {class: 'box quiet'});
  box.append(el('div', {class: 'place'}, title));
  const sync = () => {
    const e = holder.explanation;
    if (e && !Object.values(e).some(s => (s || '').trim())) delete holder.explanation;
  };
  const field = lang => {
    const t = el('textarea', {rows: 2});
    t.value = (holder.explanation || {})[lang] || '';
    t.addEventListener('input', () => {
      holder.explanation = holder.explanation || emptyTexts();
      holder.explanation[lang] = t.value;
      sync();
    });
    return el('label', {}, [el('span', {}, 'in ' + languageName(lang)), t]);
  };
  box.append(el('div', {class: 'row'}, S.langs.map(field)));
  return box;
}

// A variant's name fills in its code until the code is edited by hand.
function labelWithCode(holder, title, codeTitle, hint) {
  holder.labels = holder.labels || emptyTexts();
  const code = textField(holder, 'id', codeTitle, {hint, placeholder: 'fills itself in'});
  const input = code.querySelector('input');
  const de = textField(holder.labels, 'de', title, {onInput: () => {
    if (!holder._manualId) { holder.id = slug(holder.labels.de); input.value = holder.id; }
  }});
  input.addEventListener('input', () => { holder._manualId = true; });
  return [de, code];
}
function areaField(obj, key, title) {
  const t = el('textarea');
  t.value = obj[key] || '';
  t.addEventListener('input', () => obj[key] = t.value);
  return el('label', {}, [el('span', {}, title), t]);
}

function variantBlock(v, i) {
  const box = el('div', {class: 'box'});
  box.append(el('div', {class: 'row'}, [
    (() => {
      const s = el('select');
      for (const k of ['simple', 'composite']) {
        s.append(el('option', {value: k, ...(v.kind === k ? {selected: true} : {})},
          k === 'simple' ? 'simple' : 'composite (comes apart)'));
      }
      s.addEventListener('change', () => {
        v.kind = s.value;
        if (v.kind === 'composite') {
          delete v.destinations;
          v.parts = v.parts || [newPart(), newPart()];
        } else {
          delete v.parts;
          v.destinations = v.destinations || [];
        }
        render();
      });
      return el('label', {}, [el('span', {}, 'kind'), s]);
    })()
  ]));
  // A variant's name tells versions of an object apart. While there is one version
  // there is nothing to tell apart — and nothing to ask.
  if (draft.variants.length > 1) {
    box.append(el('div', {class: 'row'}, [
      ...labelWithCode(v, 'what the variant is called, de', 'variant code',
                       'never shown to the player'),
      ...translations().map(l => textField(v.labels, l, 'the same, ' + l))
    ]));
  } else {
    box.append(el('div', {class: 'place'},
      'one variant — it needs no name; the fields appear when a second is added'));
  }
  // A variant's own reason makes sense only next to another variant: for the
  // only one it is the same as the object's general reason.
  if (draft.variants.length > 1) {
    box.append(optionalReason(v, 'why this variant goes exactly here — optional'));
  }
  if (v.kind === 'composite') {
    (v.parts || []).forEach((part, j) => {
      const pb = el('div', {class: 'box'});
      pb.append(el('div', {class: 'row'}, [
        ...labelWithCode(part, 'the part — name, de', 'part code',
                         'never shown to the player'),
        ...translations().map(l => textField(part.labels, l, 'name, ' + l))
      ]));
      pb.append(destPicker(part));
      pb.append(optionalReason(part, 'why this part goes exactly here — optional'));
      pb.append(el('button', {class: 'link', onclick: () => { v.parts.splice(j, 1); render(); }},
        'remove part'));
      box.append(pb);
    });
    box.append(el('button', {onclick: () => { v.parts.push(newPart()); render(); }}, '+ part'));
  } else {
    box.append(destPicker(v));
  }
  if (draft.variants.length > 1) {
    box.append(el('div', {}, el('button', {
      class: 'link', onclick: () => { draft.variants.splice(i, 1); render(); }
    }, 'remove variant')));
  }
  return box;
}

const newPart = () => ({id: '', labels: emptyTexts(), destinations: []});
const newVariant = () => ({id: '', kind: 'simple', labels: emptyTexts(), destinations: []});

function sourceBlock(src, title, rerender) {
  const b = el('div', {class: 'box'});
  b.append(el('h3', {}, title));
  if (src.authority === 'awm') {
    b.append(el('div', {class: 'hint'}, [el('b', {}, 'lexicon entry'), src.key || '']));
  } else {
    b.append(el('div', {class: 'hint'}, [
      el('b', {}, src.authority === 'law' ? 'norm' : 'page'), src.reference || '']));
  }
  b.append(el('div', {}, el('a', {href: src.url, target: '_blank'}, 'open the source ↗')));
  const name = el('input', {type: 'text', value: src.verified_by || '',
    placeholder: localStorage.getItem('who') || 'your name'});
  name.addEventListener('input', () => { src.verified_by = name.value; localStorage.setItem('who', name.value); });
  const when = el('input', {type: 'text', value: src.verified_on || '', placeholder: S.today});
  when.addEventListener('input', () => src.verified_on = when.value);
  b.append(el('div', {class: 'row'}, [
    el('label', {}, [el('span', {}, 'verified by'), name]),
    el('label', {}, [el('span', {}, 'verified on'), when])
  ]));
  b.append(el('button', {onclick: () => {
    src.verified_by = name.value || localStorage.getItem('who') || '';
    src.verified_on = S.today;
    if (!src.verified_by) { flash('enter a name — a signature without a name means nothing', true); return; }
    if (rerender) { name.value = src.verified_by; when.value = src.verified_on; flash('signed — do not forget to save'); }
    else render();
  }}, 'I have read it and confirm'));
  return b;
}

function render() {
  const m = document.getElementById('main');
  m.textContent = '';
  if (!draft) return;
  m.append(el('h2', {}, (draft.labels && draft.labels.de) || draft.id));
  m.append(el('div', {class: 'hint'}, [el('b', {}, 'id in the game'), draft.id]));

  if (draft._awm_tip) m.append(el('div', {class: 'hint'}, [el('b', {}, 'AWM tip'), draft._awm_tip]));
  for (const [k, v] of Object.entries(draft._awm_notes || {})) {
    m.append(el('div', {class: 'hint'}, [el('b', {}, 'AWM on ' + k), v]));
  }
  if (draft._destinations_proposed) {
    m.append(el('div', {class: 'hint'}, [el('b', {}, 'destinations filled in by machine'),
      draft._destinations_proposed]));
  }

  m.append(el('h3', {}, 'name'));
  draft.labels = draft.labels || emptyTexts();
  m.append(el('div', {class: 'row'}, S.langs.map(l => textField(draft.labels, l, l))));

  m.append(el('h3', {}, 'tier and properties'));
  const tier = el('select');
  for (let i = 1; i <= 5; i++) {
    tier.append(el('option', {value: i, ...(draft.tier === i ? {selected: true} : {})}, 'tier ' + i));
  }
  tier.addEventListener('change', () => draft.tier = +tier.value);
  m.append(el('label', {}, [el('span', {}, 'tier'), tier]));
  const attrs = el('div');
  for (const [a, title] of [['borderline', 'falls slowly, marked'],
                            ['examine', 'the object must be looked at'],
                            ['separable', 'comes apart']]) {
    const c = el('input', {type: 'checkbox', ...((draft.attrs || []).includes(a) ? {checked: true} : {})});
    c.addEventListener('change', () => {
      const set = new Set(draft.attrs || []);
      c.checked ? set.add(a) : set.delete(a);
      draft.attrs = [...set];
    });
    attrs.append(el('label', {class: 'inline'}, [c, el('span', {}, title)]));
  }
  m.append(attrs);

  m.append(el('h3', {}, 'variants and destinations'));
  draft.variants = draft.variants || [newVariant()];
  draft.variants.forEach((v, i) => m.append(variantBlock(v, i)));
  m.append(el('button', {onclick: () => { draft.variants.push(newVariant()); render(); }},
    '+ variant (told apart by a closer look)'));

  m.append(el('h3', {}, 'explanation for the player'));
  draft.explanation = draft.explanation || emptyTexts();
  m.append(el('div', {class: 'place'}, 'for the object as a whole: how the variants differ and what matters here at all'));
  S.langs.forEach(l => m.append(areaField(draft.explanation, l, 'in ' + languageName(l))));
  m.append(areaField(draft, '_note', 'a note in any language — if Claude is to write the German text'));

  m.append(el('h3', {}, 'signature'));
  m.append(sourceBlock(draft.source || {}, 'main source'));
  (draft.sources || []).forEach((s, i) => m.append(sourceBlock(s, 'additional source ' + (i + 1))));

  const msg = el('div', {class: 'msg', id: 'msg'});
  m.append(el('div', {class: 'bar'}, [
    el('button', {onclick: () => save()}, 'save'),
    el('button', {class: 'primary', onclick: () => save(true)}, 'save and move into the game'),
    msg
  ]));
  const box = el('div', {id: 'problems'});
  m.append(box);
  check();
}

function flash(text, bad) {
  const m = document.getElementById('msg');
  if (!m) return;
  m.className = 'msg ' + (bad ? 'bad' : 'ok');
  m.textContent = text;
}

async function check() {
  const r = await api('/api/validate/' + cur, draft);
  const box = document.getElementById('problems');
  box.textContent = '';
  if (r.problems.length) {
    box.append(el('ul', {class: 'problems'}, r.problems.map(p => el('li', {}, p))));
  } else {
    box.append(el('div', {class: 'msg ok'}, 'passes the check'));
  }
}

function clean(node) {
  if (Array.isArray(node)) return node.map(clean);
  if (node && typeof node === 'object') {
    const out = {};
    for (const [k, v] of Object.entries(node)) if (k !== '_manualId') out[k] = clean(v);
    return out;
  }
  return node;
}

async function save(andPromote) {
  await api('/api/draft/' + cur, clean(draft));
  if (!andPromote) { flash('saved'); await check(); S = await api('/api/state'); renderQueue(); return; }
  const r = await api('/api/promote/' + cur, {});
  if (r.ok) {
    flash('moved into the game');
    cur = null; draft = null;
    S = await api('/api/state');
    renderQueue();
    document.getElementById('main').textContent = '';
    document.getElementById('main').append(el('div', {class: 'empty'}, 'Done. Pick the next one.'));
  } else {
    flash('not moving it — see the list below', true);
    const box = document.getElementById('problems');
    box.textContent = '';
    box.append(el('ul', {class: 'problems'}, r.problems.map(p => el('li', {}, p))));
  }
}

boot();
</script></body></html>
"""


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        raw = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _json_body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or "{}")

    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path == "/":
            return self._send(200, PAGE, "text/html; charset=utf-8")
        if self.path == "/api/state":
            return self._send(200, json.dumps(state(), ensure_ascii=False))
        if self.path.startswith("/api/other/"):
            d = other_detail(self.path[len("/api/other/"):])
            if d is None:
                return self._send(404, json.dumps({"error": "no such entry"}))
            d["problems"] = other_problems(d["id"])
            return self._send(200, json.dumps(d, ensure_ascii=False))
        if self.path.startswith("/api/draft/"):
            item_id = self.path.rsplit("/", 1)[-1]
            if item_id not in draft_names():
                return self._send(404, json.dumps({"error": "no such draft"}))
            return self._send(200, json.dumps(load_draft(item_id), ensure_ascii=False))
        return self._send(404, json.dumps({"error": "not found"}))

    def do_POST(self):
        if self.path.startswith("/api/other/"):
            return self._send(200, json.dumps(other_save(self.path[len("/api/other/"):], self._json_body()),
                                              ensure_ascii=False))
        item_id = self.path.rsplit("/", 1)[-1]
        if self.path.startswith("/api/draft/"):
            if item_id not in draft_names():
                return self._send(404, json.dumps({"error": "no such draft"}))
            save_draft(item_id, self._json_body())
            return self._send(200, json.dumps({"ok": True}))
        if self.path.startswith("/api/validate/"):
            raw = self._json_body()
            return self._send(200, json.dumps({"problems": validate(item_id, raw)},
                                              ensure_ascii=False))
        if self.path.startswith("/api/promote/"):
            if item_id not in draft_names():
                return self._send(404, json.dumps({"error": "no such draft"}))
            return self._send(200, json.dumps(promote(item_id), ensure_ascii=False))
        return self._send(404, json.dumps({"error": "not found"}))


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-open", action="store_true", dest="no_open")
    a = ap.parse_args()

    if not draft_names():
        print("data/drafts/ is empty — first: python3 tools/drafts.py new ...")
    url = "http://127.0.0.1:%d/" % a.port
    server = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    print("verification form: %s   (Ctrl+C to close)" % url)
    if not a.no_open:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nclosed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
